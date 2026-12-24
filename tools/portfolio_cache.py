import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import yfinance as yf

from .finance_data import _compute_atr

# Anchor database path to the project root (not os.getcwd())
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = str(DATA_DIR / "finance.db")

VALID_SOURCES = {"manual", "kiwoom"}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_finite_positive(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _is_finite_non_negative(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def _init_db() -> None:
    """Creates the positions cache table and applies lightweight column upgrades."""
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS positions (
                ticker TEXT PRIMARY KEY,
                entry_price REAL NOT NULL,
                quantity REAL NOT NULL DEFAULT 0.0,
                peak_price REAL NOT NULL,
                active_stop REAL,
                atr_period INTEGER,
                atr_multiplier REAL,
                status TEXT NOT NULL DEFAULT 'active',
                source TEXT NOT NULL DEFAULT 'manual',
                opened_date TEXT,
                last_processed_date TEXT,
                position_updated_at TEXT NOT NULL,
                market_updated_at TEXT,
                broker_synced_at TEXT
            )
        """)
        conn.commit()


def upsert_position(
    ticker: str,
    entry_price: float,
    quantity: float = 0.0,
    source: str = "manual",
    opened_date: str | None = None,
    reset_state: bool = False,
) -> str:
    """
    Adds or updates a position in data/finance.db using a persistent high-watermark ATR stop.
    Set reset_state=True when reopening a previously closed position so old peaks/stops are cleared.

    Args:
        ticker: Stock or ETF symbol (e.g., 'NVDA', 'SMH', '005930.KS').
        entry_price: Average purchase price per share (> 0).
        quantity: Number of shares held (>= 0).
        source: Origin of the entry ('manual' or 'kiwoom').
        opened_date: Optional ISO date ('YYYY-MM-DD') when tracking/position started.
        reset_state: If True, resets peak_price to entry_price and clears active_stop.
    """
    clean_ticker = (ticker or "").strip().upper()
    if not clean_ticker:
        return "ticker cannot be empty."
    if not _is_finite_positive(entry_price):
        return "entry_price must be a finite number greater than 0."
    if not _is_finite_non_negative(quantity):
        return "quantity must be a finite number >= 0."
    if source not in VALID_SOURCES:
        return f"Unsupported source '{source}'. Allowed: {', '.join(sorted(VALID_SOURCES))}."

    _init_db()
    now = _utc_now_iso()
    broker_ts = now if source == "kiwoom" else None

    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            if reset_state:
                conn.execute("""
                    INSERT INTO positions (
                        ticker, entry_price, quantity, peak_price, active_stop,
                        atr_period, atr_multiplier, status, source, opened_date,
                        last_processed_date, position_updated_at, market_updated_at, broker_synced_at
                    )
                    VALUES (?, ?, ?, ?, NULL, NULL, NULL, 'active', ?, ?, NULL, ?, NULL, ?)
                    ON CONFLICT(ticker) DO UPDATE SET
                        entry_price = excluded.entry_price,
                        quantity = excluded.quantity,
                        peak_price = excluded.entry_price,
                        active_stop = NULL,
                        atr_period = NULL,
                        atr_multiplier = NULL,
                        status = 'active',
                        source = excluded.source,
                        opened_date = excluded.opened_date,
                        last_processed_date = NULL,
                        position_updated_at = excluded.position_updated_at,
                        market_updated_at = NULL,
                        broker_synced_at = COALESCE(excluded.broker_synced_at, positions.broker_synced_at)
                """, (clean_ticker, float(entry_price), float(quantity), float(entry_price), source, opened_date, now, broker_ts))
            else:
                conn.execute("""
                    INSERT INTO positions (
                        ticker, entry_price, quantity, peak_price, active_stop,
                        status, source, opened_date, position_updated_at, broker_synced_at
                    )
                    VALUES (?, ?, ?, ?, NULL, 'active', ?, ?, ?, ?)
                    ON CONFLICT(ticker) DO UPDATE SET
                        entry_price = excluded.entry_price,
                        quantity = excluded.quantity,
                        peak_price = MAX(positions.peak_price, excluded.entry_price),
                        status = 'active',
                        source = excluded.source,
                        opened_date = COALESCE(excluded.opened_date, positions.opened_date),
                        position_updated_at = excluded.position_updated_at,
                        broker_synced_at = COALESCE(excluded.broker_synced_at, positions.broker_synced_at)
                """, (clean_ticker, float(entry_price), float(quantity), float(entry_price), source, opened_date, now, broker_ts))
            conn.commit()

        mode = "Reset & cached" if reset_state else "Cached"
        return (
            f"{mode} {clean_ticker}: entry {entry_price:,.2f}, qty {quantity:g} "
            f"(source: {source}, status: active)."
        )
    except Exception as e:
        return f"Failed to cache position '{clean_ticker}': {e}"


def close_position(ticker: str) -> str:
    """Marks a cached position as 'closed' so it is excluded from active trailing-stop monitoring."""
    clean_ticker = (ticker or "").strip().upper()
    if not clean_ticker:
        return "ticker cannot be empty."

    _init_db()
    now = _utc_now_iso()
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cur = conn.execute(
                "UPDATE positions SET status = 'closed', quantity = 0.0, position_updated_at = ? WHERE ticker = ?",
                (now, clean_ticker),
            )
            conn.commit()
            if cur.rowcount == 0:
                return f"Position '{clean_ticker}' was not found in the cache."
        return f"Marked {clean_ticker} as closed (excluded from active stop monitoring)."
    except Exception as e:
        return f"Failed to close position '{clean_ticker}': {e}"


def get_cached_portfolio(include_closed: bool = False) -> str:
    """
    Lists cached positions in data/finance.db with persistent high-watermarks,
    active trailing stops, parameter provenance, and separate timestamps.
    """
    _init_db()
    try:
        query = """
            SELECT ticker, entry_price, quantity, peak_price, active_stop,
                   atr_period, atr_multiplier, status, source, last_processed_date,
                   position_updated_at, market_updated_at
            FROM positions
        """
        if not include_closed:
            query += " WHERE status = 'active'"
        query += " ORDER BY ticker"

        with closing(sqlite3.connect(DB_PATH)) as conn:
            rows = conn.execute(query).fetchall()

        if not rows:
            return "No active positions in the portfolio cache."

        lines = ["Cached Portfolio Positions (Persistent High-Watermark ATR Stop):"]
        for (
            ticker, entry, qty, peak, stop, atr_p, atr_m, status, source, last_bar, pos_ts, mkt_ts
        ) in rows:
            stop_str = f"{stop:,.2f}" if stop is not None else "Not calculated"
            cfg_str = f" (ATR{atr_p} x {atr_m})" if atr_p and atr_m else ""
            bar_str = last_bar if last_bar else "N/A"
            mkt_str = mkt_ts[:10] if mkt_ts else "N/A"
            lines.append(
                f"- {ticker} [{status}, {source}]: Entry {entry:,.2f} | Qty {qty:g} | "
                f"Peak {peak:,.2f} | Stop {stop_str}{cfg_str} | "
                f"Last Bar {bar_str} | Pos Upd {pos_ts[:10]} | Mkt Upd {mkt_str}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Failed to read cached portfolio: {e}"


def update_portfolio_watermarks(
    chandelier_period: int = 22,
    atr_multiplier: float = 3.0,
) -> str:
    """
    Updates persistent high-watermark ATR trailing stops for active positions.
    Processes all new daily highs since last_processed_date so peaks between runs
    are not missed. Network fetches occur outside SQLite write transactions.

    Note: This implements a persistent high-watermark ATR stop (ratchets upward only),
    distinct from the raw rolling 22-day Chandelier Exit in finance_data.py.
    """
    if not isinstance(chandelier_period, int) or chandelier_period < 2:
        return "chandelier_period must be an integer >= 2."
    if not _is_finite_positive(atr_multiplier):
        return "atr_multiplier must be a finite number greater than 0."

    _init_db()
    now = _utc_now_iso()

    # 1. Read active positions and close DB connection BEFORE network requests
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            rows = conn.execute("""
                SELECT ticker, entry_price, peak_price, active_stop, last_processed_date
                FROM positions
                WHERE status = 'active'
                ORDER BY ticker
            """).fetchall()
    except Exception as e:
        return f"Failed to load active positions: {e}"

    if not rows:
        return "No active positions in the portfolio cache to update."

    # 2. Fetch market data and compute updates outside any write transaction
    updates = []
    reports = ["Portfolio Persistent High-Watermark ATR Stop Update:"]

    for ticker, entry, prev_peak, prev_stop, last_processed_date in rows:
        try:
            df = yf.Ticker(ticker).history(period="6mo")
            df = df.dropna(subset=["Close", "High", "Low", "Volume"])
            if len(df) < chandelier_period:
                reports.append(f"- {ticker}: Skipped (got {len(df)} bars, need {chandelier_period}).")
                continue

            current_price = float(df["Close"].iloc[-1])
            latest_bar_date = df.index[-1].strftime("%Y-%m-%d")

            if not _is_finite_positive(current_price):
                reports.append(f"- {ticker}: Skipped (invalid market price).")
                continue

            atr = _compute_atr(df, period=chandelier_period)
            if not _is_finite_positive(atr):
                reports.append(f"- {ticker}: Skipped (invalid ATR value).")
                continue

            # Process all highs after last_processed_date so missed days are captured
            if last_processed_date:
                new_bars = df[df.index.strftime("%Y-%m-%d") > last_processed_date]
            else:
                new_bars = df.tail(1)

            window_high = float(new_bars["High"].max()) if not new_bars.empty else float(df["High"].iloc[-1])
            new_peak = max(float(prev_peak), window_high, current_price)

            # Evaluate breach against the PREVIOUS stop first (before tightening)
            prev_breach = prev_stop is not None and current_price <= prev_stop

            candidate_stop = new_peak - (atr_multiplier * atr)
            new_stop = max(float(prev_stop), candidate_stop) if prev_stop is not None else candidate_stop
            new_breach = current_price <= new_stop

            updates.append((new_peak, new_stop, chandelier_period, float(atr_multiplier), latest_bar_date, now, ticker))

            pnl_pct = ((current_price - entry) / entry) * 100.0
            if prev_breach:
                status = "ALERT: BELOW EXISTING STOP"
            elif new_breach:
                status = "WATCH: AT/BELOW NEWLY CALCULATED STOP"
            else:
                status = "Above stop"

            reports.append(
                f"- {ticker} ({latest_bar_date}): Price {current_price:,.2f} ({pnl_pct:+.1f}%) | "
                f"Peak {new_peak:,.2f} | Persistent Stop {new_stop:,.2f} [{status}]"
            )
        except Exception as e:
            reports.append(f"- {ticker}: Error updating ({e})")

    # 3. Short atomic SQLite write using upward-only MAX guards
    if updates:
        try:
            with closing(sqlite3.connect(DB_PATH)) as conn:
                for new_peak, new_stop, atr_p, atr_m, last_bar, mkt_ts, ticker in updates:
                    conn.execute("""
                        UPDATE positions
                        SET peak_price = MAX(peak_price, ?),
                            active_stop = CASE
                                WHEN active_stop IS NULL THEN ?
                                ELSE MAX(active_stop, ?)
                            END,
                            atr_period = ?,
                            atr_multiplier = ?,
                            last_processed_date = ?,
                            market_updated_at = ?
                        WHERE ticker = ? AND status = 'active'
                    """, (new_peak, new_stop, new_stop, atr_p, atr_m, last_bar, mkt_ts, ticker))
                conn.commit()
        except Exception as e:
            return f"Computed market updates, but failed to persist to DB: {e}"

    return "\n".join(reports)


def sync_brokerage_holdings() -> str:
    """
    Syncs holdings from Kiwoom Securities (키움증권) REST API into data/finance.db.
    Requires KIWOOM_APP_KEY, KIWOOM_APP_SECRET, and KIWOOM_ACCOUNT_NO in .env.
    """
    app_key = os.getenv("KIWOOM_APP_KEY")
    app_secret = os.getenv("KIWOOM_APP_SECRET")
    account_no = os.getenv("KIWOOM_ACCOUNT_NO")

    if not all([app_key, app_secret, account_no]):
        missing = [
            name
            for name, val in [
                ("KIWOOM_APP_KEY", app_key),
                ("KIWOOM_APP_SECRET", app_secret),
                ("KIWOOM_ACCOUNT_NO", account_no),
            ]
            if not val
        ]
        return (
            f"Kiwoom REST API credentials not configured in .env (missing: {', '.join(missing)}). "
            "Add them once your Kiwoom Open API keys are issued, or use upsert_position() to test locally."
        )

    return (
        "Kiwoom REST API keys detected, but the live balance endpoint mapping "
        "is not wired yet. Check your Kiwoom API portal credentials/endpoint docs "
        "for your account type (domestic vs. overseas) to complete this adapter."
    )