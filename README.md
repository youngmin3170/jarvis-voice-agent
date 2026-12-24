# J.A.R.V.I.S. — Local-First Voice & Financial Analysis Agent

A modular, local-first AI personal assistant powered by Google Gemini (`google-genai`), combining offline voice activation, local RAG over personal documents, sandboxed Docker code execution, and quantitative financial/portfolio monitoring tools.

---

## 1. Architecture & Directory Layout

```text
jarvis-voice-agent/
├── main.py                    # Wake-word loop, active follow-up session, Gemini chat
├── prompt.md                  # Assistant persona & TTS-friendly formatting rules
├── pyproject.toml             # Project dependencies (managed with uv)
├── Dockerfile                 # jarvis-quant image (numpy, pandas, yfinance, matplotlib)
├── data/                      # Local SQLite portfolio cache (finance.db, gitignored)
├── chroma_db/                 # Persistent ChromaDB vector store + manifest (gitignored)
├── indexing/                  # SHA-256 fingerprinting & SQLite manifest for RAG sync
├── benchmarks/                # Re-indexing & ChromaDB inspection scripts
├── utils/                     # Temp audio cleanup & Korean/English geocoding helpers
├── workspace/                 # Sandboxed directory mounted into Docker (/app)
│   └── knowledge_base/        # Personal docs (.txt, .pdf, .docx, .xlsx, gitignored)
└── tools/
    ├── __init__.py            # Exports ALL_TOOLS to Gemini (excludes audio flow loops)
    ├── wakeword.py            # Offline "Hey Jarvis" detection (openWakeWord + ONNX)
    ├── listen.py              # Local STT (faster-whisper small, int8, Silero VAD)
    ├── voice.py               # TTS: ElevenLabs primary -> edge-tts fallback (pygame)
    ├── weather.py             # Open-Meteo real-time & forecast (wttr.in fallback)
    ├── search.py              # DuckDuckGo (ddgs) search + trafilatura page reader
    ├── files.py               # Sandboxed workspace file ops (commonpath guarded)
    ├── terminal.py            # Ephemeral Docker execution sandbox (jarvis-quant)
    ├── knowledge.py           # Local RAG (ChromaDB + all-MiniLM-L6-v2 + filelock)
    ├── finance_data.py        # 22-day Chandelier Exit, RSI(14), SMA-50, volume ratio
    ├── sector_scanner.py      # 11 US industry ETFs + chunked local FinBERT sentiment
    └── portfolio_cache.py     # SQLite persistent high-watermark ATR stop + Kiwoom stub