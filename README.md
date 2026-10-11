# AI & Data Watch (AI&D Watch)

Turn market and tech intelligence into searchable knowledge and a daily digest ready for review.

## Features
- **Deterministic Pre-Parsing:** Canonical URL normalization (stripping UTM tracking params), 48h recency drop window, and boilerplate-free body text extraction via `trafilatura`.
- **Search & RSS Ingestion:** RSS feeds (`feedparser`) and free DuckDuckGo keyword queries (`duckduckgo_search`).
- **Modular LLM Providers (Gemini → Ollama):** `aidwatch/llm/` holds one connector per backend behind a shared `LLMProvider` interface. Gemini (`langchain-google-genai`) is used by default and steps through 15 models on rate limits or quota errors:
  `gemini-3.8-flash` -> `gemini-3.7-flash` -> `gemini-3.6-flash` -> `gemini-3.1-pro` -> `gemini-3.5-flash` -> `gemini-3-flash` -> `gemini-2.5-pro` -> `gemini-3.1-flash-lite` -> `gemini-3.5-flash-lite` -> `gemini-2.5-flash` -> `gemini-2-flash` -> `gemini-2.5-flash-lite` -> `gemini-2-flash-lite` -> `gemma-4-31b` -> `gemma-4-26b`.
  If every Gemini model fails (or no `GEMINI_API_KEY` is set), it falls back to local models served by [Ollama](https://ollama.com) (`langchain-ollama`). Order and models are set via `LLM_PROVIDERS`, `OLLAMA_BASE_URL` and `OLLAMA_MODELS`. To add a backend, subclass `LLMProvider` and register it in `PROVIDERS`.
- **Structured Output Synthesis:** LangChain `with_structured_output` against a Pydantic schema for title, summary, theme, industry, and relevance scoring (0-100) with 1 retry on malformed output.
- **Weighted 0-100 Scoring:** Source Tier + LLM Relevance + Recency with transparent breakdown display in the UI.
- **SQLite + FTS5:** High-performance local search engine.
- **Daily Markdown Digest:** Aggregates top 10 items grouped by theme with direct links and executive summaries.
- **Minimal UI:** HTMX + Tailwind CSS interface with live filters (Theme, Industry, Score, Keywords) and manual "Run Now" trigger.
- **Visitor & Admin Roles:** Anyone can browse the feed, digest and run history without logging in. Logging in as admin (`ADMIN_USERNAME` / `ADMIN_PASSWORD`, default `admin` / `admin`) unlocks "Run Now" and Settings. Set `SESSION_SECRET` so admin sessions survive restarts.

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure Environment & Settings
Copy `.env.example` to `.env` and add your Gemini API key:
```bash
cp .env.example .env
```
Edit `.env`:
```env
GEMINI_API_KEY=your_gemini_api_key_here
LLM_PROVIDERS=gemini,ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODELS=llama3.1:8b
ADMIN_USERNAME=admin
ADMIN_PASSWORD=admin
SESSION_SECRET=a-long-random-string
DATABASE_PATH=aidwatch.db
CONFIG_PATH=config.yaml
```

Customize [config.yaml](file:///d:/dev/Projects/PAF-v2/config.yaml) to configure:
- Your personal **Interest Profile**
- RSS feeds and search queries
- Scoring weights
- Cron run schedule

### 3. Run the Web Application
```bash
uvicorn aidwatch.main:app --reload --port 8000
```
Open your browser at `http://127.0.0.1:8000`.

---

## Verification & Testing
Run the offline verification test suite:
```bash
python test_pipeline.py
```

