import pandas as pd
import trafilatura
import yfinance as yf
from ddgs import DDGS

from .finance_data import _compute_atr, _compute_rsi

# 11 Industry-Specific Major US ETFs 
INDUSTRY_ETFS = {
    "Semiconductors": "SMH",
    "Software & Cloud": "IGV",
    "Cybersecurity": "CIBR",
    "Biotech": "XBI",
    "Aerospace & Defense": "ITA",
    "Regional Banks": "KRE",
    "Homebuilders": "XHB",
    "Gold Miners": "GDX",
    "Oil & Gas Exploration": "XOP",
    "Retail": "XRT",
    "Clean Energy & Solar": "TAN",
}

# Lazy-loaded FinBERT pipeline (initialized only when sentiment analysis is called)
_finbert_pipeline = None


def _get_finbert():
    """Loads ProsusAI/finbert locally on first use."""
    global _finbert_pipeline
    if _finbert_pipeline is None:
        from transformers import pipeline

        print("[System Init]: Loading local FinBERT sentiment model (first call only)...")
        _finbert_pipeline = pipeline(
            "text-classification",
            model="ProsusAI/finbert",
            top_k=None,
            truncation=True,
            max_length=512,
        )
    return _finbert_pipeline


def _resolve_industry(query: str) -> tuple[str | None, str | None, str | None]:
    """
    Resolves a user query to an (industry_name, ticker) pair from INDUSTRY_ETFS.
    Returns (industry_name, ticker, error_message).
    """
    cleaned = query.strip()
    if not cleaned:
        return None, None, "Industry query cannot be empty."

    cleaned_lower = cleaned.lower()
    cleaned_upper = cleaned.upper()

    # Exact industry name or ticker match
    for name, sym in INDUSTRY_ETFS.items():
        if name.lower() == cleaned_lower or sym == cleaned_upper:
            return name, sym, None

    # Substring match with ambiguity check
    matches = [(name, sym) for name, sym in INDUSTRY_ETFS.items() if cleaned_lower in name.lower()]
    if len(matches) == 1:
        return matches[0][0], matches[0][1], None
    if len(matches) > 1:
        options = ", ".join(f"{name} ({sym})" for name, sym in matches)
        return None, None, f"Ambiguous industry '{cleaned}'. Matches: {options}."

    # Allow arbitrary industry name with no mapped ETF
    return cleaned, None, None


def _chunk_text(text: str, words_per_chunk: int = 300, max_chunks: int = 6) -> list[str]:
    """Splits long article text into ~300-word chunks to fit FinBERT's 512-token limit."""
    words = text.split()
    if not words:
        return []
    chunks = []
    for i in range(0, len(words), words_per_chunk):
        chunk = " ".join(words[i : i + words_per_chunk])
        if len(chunk) > 40:
            chunks.append(chunk)
        if len(chunks) >= max_chunks:
            break
    return chunks


def _score_text_with_finbert(text: str) -> dict | None:
    """
    Runs FinBERT across chunked text and returns averaged probabilities + net score.
    Returns None if no valid chunks are available to score.
    """
    chunks = _chunk_text(text)
    if not chunks:
        return None

    classifier = _get_finbert()
    total_pos = 0.0
    total_neg = 0.0
    total_neu = 0.0

    for chunk in chunks:
        results = classifier(chunk)[0]
        scores = {item["label"].lower(): float(item["score"]) for item in results}
        total_pos += scores.get("positive", 0.0)
        total_neg += scores.get("negative", 0.0)
        total_neu += scores.get("neutral", 0.0)

    n = len(chunks)
    avg_pos = total_pos / n
    avg_neg = total_neg / n
    avg_neu = total_neu / n
    avg_net = avg_pos - avg_neg

    if avg_net >= 0.15:
        label = "positive"
    elif avg_net <= -0.15:
        label = "negative"
    else:
        label = "neutral"

    return {
        "net": avg_net,
        "pos": avg_pos,
        "neg": avg_neg,
        "neu": avg_neu,
        "label": label,
        "chunks": n,
    }


def scan_industry_etfs(period: str = "6mo") -> str:
    """
    Compares the 11 major US industry ETFs by 1-month return (21 intervals),
    3-month return (63 intervals), RSI(14), and distance from the 22-day Chandelier Exit.

    Args:
        period: Historical lookback window for indicator calculation (default '6mo').
    """
    print(f"\n[J.A.R.V.I.S. Internal]: Scanning {len(INDUSTRY_ETFS)} industry ETFs...")
    rows = []
    skipped = []

    for industry, ticker in INDUSTRY_ETFS.items():
        try:
            df = yf.Ticker(ticker).history(period=period)
            df = df.dropna(subset=["Close", "High", "Low", "Volume"])
            if len(df) < 64:
                skipped.append(f"{ticker} (only {len(df)} bars, need 64)")
                continue

            close = float(df["Close"].iloc[-1])
            as_of = df.index[-1].strftime("%Y-%m-%d")
            # iloc[-22] = 21 trading-session intervals; iloc[-64] = 63 intervals
            ret_1m = ((close - float(df["Close"].iloc[-22])) / float(df["Close"].iloc[-22])) * 100.0
            ret_3m = ((close - float(df["Close"].iloc[-64])) / float(df["Close"].iloc[-64])) * 100.0

            rsi_14 = _compute_rsi(df["Close"], period=14)
            rolling_peak = float(df["High"].tail(22).max())
            atr_22 = _compute_atr(df, period=22)
            chandelier = rolling_peak - (3.0 * atr_22)
            stop_buf_pct = ((close - chandelier) / close) * 100.0

            rows.append(
                {
                    "industry": industry,
                    "ticker": ticker,
                    "as_of": as_of,
                    "close": close,
                    "ret_1m": ret_1m,
                    "ret_3m": ret_3m,
                    "rsi_14": rsi_14,
                    "stop_buf_pct": stop_buf_pct,
                }
            )
        except Exception as e:
            skipped.append(f"{ticker} ({e})")
            print(f"[System Warning]: Skipped {ticker} ({industry}): {e}")

    if not rows:
        return "Could not retrieve market data for any industry ETFs."

    rows.sort(key=lambda r: r["ret_1m"], reverse=True)

    lines = [
        f"Industry ETF Momentum Scan (sorted by 1M return | coverage: {len(rows)}/{len(INDUSTRY_ETFS)} ETFs | lookback: {period}):"
    ]
    for r in rows:
        lines.append(
            f"- {r['industry']} ({r['ticker']}, {r['as_of']}): Price {r['close']:,.2f} | "
            f"1M: {r['ret_1m']:+.1f}% | 3M: {r['ret_3m']:+.1f}% | "
            f"RSI(14): {r['rsi_14']:.1f} | Chandelier(22) buffer: {r['stop_buf_pct']:+.1f}%"
        )

    if skipped:
        lines.append(f"Skipped/Missing ETFs: {', '.join(skipped)}")

    return "\n".join(lines)


def analyze_industry_sentiment(industry: str, max_articles: int = 3) -> str:
    """
    Searches recent weekly news for a specific industry, extracts full article text
    via trafilatura, and scores observed news sentiment locally with ProsusAI/finbert.
    Falls back to search snippets if an article cannot be scraped.

    Args:
        industry: Industry name or ETF ticker (e.g., 'Cybersecurity', 'Semiconductors', 'CIBR').
        max_articles: Maximum number of articles to fetch and analyze (default 3, range 1-10).
    """
    if not isinstance(max_articles, int) or max_articles < 1 or max_articles > 10:
        return "max_articles must be an integer between 1 and 10."

    query_term, matched_ticker, err = _resolve_industry(industry)
    if err:
        return err

    search_query = f"{query_term} industry market outlook earnings news"
    print(f"\n[J.A.R.V.I.S. Internal]: Running FinBERT sentiment scan for '{query_term}'...")

    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(search_query, max_results=max_articles + 2, timelimit="w"))

        if not results:
            return f"No recent news articles found for '{query_term}'."

        article_reports = []
        valid_scores = []
        failed_sources = 0

        for res in results:
            if len(valid_scores) >= max_articles:
                break

            title = res.get("title", "No Title")
            url = res.get("href", "")
            snippet = res.get("body", "")

            try:
                source_mode = "full article"
                text_to_score = ""

                if url:
                    try:
                        downloaded = trafilatura.fetch_url(url)
                        if downloaded:
                            extracted = trafilatura.extract(downloaded)
                            if extracted and len(extracted.split()) >= 80:
                                text_to_score = extracted
                    except Exception as e:
                        print(f"[System Warning]: Extraction failed for {url}: {e}")

                if not text_to_score:
                    text_to_score = f"{title}. {snippet}".strip()
                    source_mode = "snippet fallback"

                scored = _score_text_with_finbert(text_to_score)
                if scored is None:
                    failed_sources += 1
                    print(f"[System Warning]: No scorable text chunks for '{title}'.")
                    continue

                valid_scores.append(scored["net"])
                idx = len(valid_scores)
                article_reports.append(
                    f"{idx}. {title}\n"
                    f"   Source: {url} ({source_mode}, {scored['chunks']} chunk(s))\n"
                    f"   FinBERT Observed Sentiment: {scored['net']:+.2f} ({scored['label']}) "
                    f"[pos={scored['pos']:.2f}, neu={scored['neu']:.2f}, neg={scored['neg']:.2f}]"
                )
            except Exception as e:
                failed_sources += 1
                print(f"[System Warning]: Sentiment scoring failed for '{title}': {e}")

        if not valid_scores:
            return f"Could not score any retrieved articles for '{query_term}'."

        avg_score = sum(valid_scores) / len(valid_scores)
        min_score = min(valid_scores)
        max_score = max(valid_scores)

        if avg_score >= 0.15:
            overall = "POSITIVE"
        elif avg_score <= -0.15:
            overall = "NEGATIVE"
        else:
            overall = "NEUTRAL / MIXED"

        ticker_label = f" ({matched_ticker})" if matched_ticker else ""
        header = [
            f"Industry News Sentiment Report: {query_term}{ticker_label}",
            f"- Observed Sentiment (mean net): {avg_score:+.2f} ({overall}) across {len(valid_scores)} scored source(s)",
            f"- Score Range (disagreement): {min_score:+.2f} to {max_score:+.2f}"
            + (f" | Skipped/unscorable: {failed_sources}" if failed_sources else ""),
            "- Analyzed Articles:",
        ]
        return "\n".join(header + article_reports)

    except Exception as e:
        return f"Industry sentiment analysis failed for '{query_term}': {e}"