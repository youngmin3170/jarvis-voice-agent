import numpy as np
import pandas as pd
import yfinance as yf


def _compute_rsi(close: pd.Series, period: int = 14) -> float:
    """Computes Wilder's RSI(period) for the latest observation with edge-case handling."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    latest_gain = float(avg_gain.iloc[-1])
    latest_loss = float(avg_loss.iloc[-1])

    if latest_gain == 0.0 and latest_loss == 0.0:
        return 50.0
    if latest_loss == 0.0:
        return 100.0
    if latest_gain == 0.0:
        return 0.0

    rs = latest_gain / latest_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def _compute_atr(df: pd.DataFrame, period: int = 22) -> float:
    """Computes the rolling Average True Range (ATR) using Wilder's smoothing."""
    high = df["High"]
    low = df["Low"]
    prev_close = df["Close"].shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return float(atr.iloc[-1])


def analyze_ticker_exit(
    ticker: str,
    entry_price: float = 0.0,
    period: str = "6mo",
    chandelier_period: int = 22,
    atr_multiplier: float = 3.0,
) -> str:
    """
    Analyzes a stock or sector ETF using the 22-period Chandelier Exit
    (volatility-adjusted trailing stop), peak drawdown, and momentum exhaustion indicators.

    Args:
        ticker: Stock or ETF symbol.
        entry_price: Optional average purchase price to compute unrealized gain/loss (0.0 if not held).
        period: Historical lookback window for trend indicators (default '6mo').
        chandelier_period: Lookback trading days for Highest High & ATR (default 22).
        atr_multiplier: ATR multiplier for the Chandelier trailing stop (default 3.0).
    """
    clean_ticker = ticker.strip().upper()
    print(f"\n[J.A.R.V.I.S. Internal]: Analyzing market & exit signals for '{clean_ticker}'...")

    try:
        df = yf.Ticker(clean_ticker).history(period=period)
        df = df.dropna(subset=["Close", "High", "Low", "Volume"])

        min_bars = max(chandelier_period, 50)
        if df.empty or len(df) < min_bars:
            return (
                f"Insufficient market data found for '{clean_ticker}' "
                f"(got {len(df)} bars, need at least {min_bars}). Verify the ticker symbol or period."
            )

        current_price = float(df["Close"].iloc[-1])
        latest_date = df.index[-1].strftime("%Y-%m-%d")

        # Textbook Chandelier Exit: Rolling 22-day Highest High & 22-day ATR
        recent_window = df.tail(chandelier_period)
        rolling_peak_high = float(recent_window["High"].max())
        rolling_peak_date = recent_window["High"].idxmax().strftime("%Y-%m-%d")
        atr = _compute_atr(df, period=chandelier_period)
        chandelier_stop = rolling_peak_high - (atr_multiplier * atr)
        dist_to_stop_pct = ((current_price - chandelier_stop) / current_price) * 100.0

        # Drawdown from the rolling 22-day peak
        drawdown_pct = ((current_price - rolling_peak_high) / rolling_peak_high) * 100.0

        # Momentum & Trend Extension
        rsi_14 = _compute_rsi(df["Close"], period=14)
        sma_50 = float(df["Close"].tail(50).mean())
        ext_above_sma50_pct = ((current_price - sma_50) / sma_50) * 100.0

        # Volume Ratio (latest vs PRIOR 20 trading days, excluding latest bar)
        avg_vol_20 = float(df["Volume"].iloc[-21:-1].mean())
        latest_vol = float(df["Volume"].iloc[-1])
        vol_ratio = latest_vol / avg_vol_20 if avg_vol_20 > 0 else 1.0

        # Build objective signal observations
        signals = []
        if current_price <= chandelier_stop:
            signals.append("Price is at or below the Chandelier Exit level.")
        elif dist_to_stop_pct <= 3.0:
            signals.append(f"Price is within {dist_to_stop_pct:.1f}% above the Chandelier Exit level.")

        if rsi_14 >= 75:
            signals.append(f"RSI(14) is {rsi_14:.1f} (>=75, elevated overbought zone).")
        elif rsi_14 <= 35:
            signals.append(f"RSI(14) is {rsi_14:.1f} (<=35, oversold zone).")

        if ext_above_sma50_pct >= 30.0:
            signals.append(f"Price is {ext_above_sma50_pct:.1f}% above the 50-day SMA.")

        if vol_ratio >= 1.8 and df["Close"].iloc[-1] < df["Close"].iloc[-2]:
            signals.append(
                f"Volume is {vol_ratio:.1f}x the prior 20-day average on a down day."
            )

        if not signals:
            signals.append("No predefined risk thresholds triggered.")

        # Format output
        lines = [
            f"Technical & Exit Analysis for {clean_ticker} (as of {latest_date} | Chandelier: {chandelier_period}d, {atr_multiplier}x ATR):",
            f"- Current Price: {current_price:,.2f}",
            f"- {chandelier_period}d Rolling Peak High: {rolling_peak_high:,.2f} (on {rolling_peak_date}) | Drawdown: {drawdown_pct:.2f}%",
        ]

        if entry_price > 0:
            unrealized_pct = ((current_price - entry_price) / entry_price) * 100.0
            lines.append(f"- Position PnL (Entry {entry_price:,.2f}): Current {unrealized_pct:+.2f}%")

        lines.extend([
            f"- Chandelier Exit Stop (ATR{chandelier_period}={atr:,.2f}): {chandelier_stop:,.2f} "
            f"({dist_to_stop_pct:+.2f}% buffer)",
            f"- Indicators: RSI(14) = {rsi_14:.1f} | 50-SMA = {sma_50:,.2f} ({ext_above_sma50_pct:+.1f}%) | "
            f"Volume = {vol_ratio:.2f}x prior 20d avg",
            "- Signal Observations:",
        ])
        for s in signals:
            lines.append(f"  * {s}")

        return "\n".join(lines)

    except Exception as e:
        return f"Failed to analyze '{clean_ticker}': {e}"