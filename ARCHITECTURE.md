# Architecture

AI & Data Watch collects market and tech news, has an LLM summarize, classify and score each item, stores the results, and serves a searchable feed plus a daily top-10 digest.

## Current: single Python app

One FastAPI process holds the web UI, the ingestion pipeline and the scheduler.

```mermaid
flowchart LR
    Visitor(["Visitor (read-only)"]) --> UI
    Admin(["Admin (logged in)"]) --> UI

    subgraph App["FastAPI app (Python)"]
        UI["Web UI<br/>Jinja + HTMX + Tailwind<br/>Feed, Digest, Runs, Settings"]
        Auth["Session auth<br/>admin vs visitor"]
        Sched["APScheduler<br/>daily cron + Run now"]
        Pipe["Ingestion pipeline"]
        LLM["LLM client<br/>provider fallback"]
        Digest["Digest generator"]
        UI --> Auth
        UI -- "Run now" --> Sched
        Sched --> Pipe
        Pipe --> LLM
        Pipe --> Digest
    end

    Pipe -- "fetch" --> Sources["RSS feeds<br/>DuckDuckGo search<br/>article pages"]
    LLM -- "1st choice" --> Gemini["Gemini API<br/>12-model cascade"]
    LLM -- "fallback" --> Ollama["Ollama<br/>local models"]
    UI --> DB
    Pipe --> DB
    Digest --> DB
    DB[("SQLite + FTS5<br/>or Postgres / Supabase<br/>items, digests, ingestion_runs")]
    UI -- "read / write" --> Cfg["config.yaml<br/>schedule, weights, sources,<br/>themes, interest profile"]
```

| Part | Where | What it does |
|---|---|---|
| Web UI | `aidwatch/web/` (app, one router per area in `routes/`), `templates/`, `static/` | Feed with filters and full-text search, digest, Runs page (live progress, next run, history), Settings |
| Auth | `aidwatch/auth.py` | Signed session cookie. Visitors read; the admin can also run and configure |
| Scheduler | `aidwatch/scheduler.py` | Daily cron and manual runs, one at a time, with live progress |
| Pipeline | `aidwatch/ingest.py`, `parser.py` | Collect, clean URLs, drop items older than 48h, dedupe, extract text, analyze with the LLM, score, store |
| LLM | `aidwatch/llm/` | Gemini first, Ollama if Gemini fails. Structured output: title, summary, theme, industry, relevance and its rationale, client implication, eminence angle, content type, entities |
| Scoring | `aidwatch/scorer.py` | Weighted 0–100: source tier + LLM relevance + recency |
| Digest | `aidwatch/digest.py` | Top 10 of the day grouped by theme, as Markdown |
| Topic briefs | `aidwatch/topic_brief.py`, `templates/brief.html` | On-demand cited brief (summary, key facts, talking points) from the feed's current filters, stored in `topic_briefs`, Markdown export |
| Sharing | `aidwatch/share.py`, `aidwatch/citations.py` | Citation lines and signal permalinks; numbered citations shared by the overview and briefs |
| Prospect Watch | `aidwatch/prospects.py`, `aidwatch/tenders.py`, `templates/prospects.html` | Company news search (keywords per language) and feeds, public tenders (TED, BOAMP), robots.txt/TDM-aware fetching, LLM need signals, one open proposal draft per company, team follow-up and CSV export (admin only) |
| Storage | `aidwatch/db/` (facade in `__init__.py`, `sqlite.py`, `postgres.py`, shared SQL in `base.py`) | SQLite by default, Postgres when `DATABASE_URL` is set. Prospect Watch adds `prospect_signals`, `proposals` and `prospect_companies` (follow-up) |

## Target: backend in n8n

n8n is already available in the deployment environment, so the backend (scheduling, pipeline, LLM calls, API) can move there instead of hosting a Python service. The UI and the data model stay the same.

```mermaid
flowchart LR
    Visitor(["Visitor (read-only)"]) --> UI
    Admin(["Admin (logged in)"]) --> UI

    UI["Web UI<br/>same pages as today<br/>static site or thin server"]

    subgraph N8N["n8n (backend)"]
        API["Webhook workflows<br/>items, search, digest, runs,<br/>run now, settings"]
        Cron["Schedule Trigger<br/>daily"]
        Ingest["Ingestion workflow<br/>RSS Read, HTTP Request,<br/>HTML / Code nodes"]
        AI["LLM chain + structured output parser<br/>Gemini model, Ollama on error"]
        Dig["Digest workflow"]
        API -- "run now" --> Ingest
        Cron --> Ingest
        Ingest --> AI
        Ingest --> Dig
    end

    UI -- "HTTPS + auth header" --> API
    Ingest -- "fetch" --> Sources["RSS feeds<br/>search<br/>article pages"]
    AI --> Gemini["Gemini API"]
    AI -. "fallback" .-> Ollama["Ollama"]
    API --> PG
    Ingest --> PG
    Dig --> PG
    PG[("Postgres / Supabase<br/>items, digests, ingestion_runs,<br/>settings")]
```

### What moves where

| Today (Python) | In n8n |
|---|---|
| APScheduler cron + Run now | Schedule Trigger + a Webhook that starts the same workflow |
| `ingest.py` collect, filter, dedupe | RSS Read and HTTP Request nodes, Code node for URL cleanup, 48h filter and scoring, Postgres lookup for dedupe |
| `trafilatura` text extraction | HTML node or Code node (simpler extraction; quality to check) |
| `aidwatch/llm/` provider fallback | LLM chain with a Gemini chat model; on error, a second branch with an Ollama chat model |
| `digest.py` | Workflow that runs after ingestion: top 10 query, Markdown build, insert |
| `db.py` (SQLite or Postgres) | Postgres only (the Postgres schema and full-text search already exist in `aidwatch/db/postgres.py`) |
| `config.yaml` | `settings` table, edited through a Settings webhook |
| Live run progress (in memory) | `ingestion_runs` row updated by the workflow, plus n8n's own execution log |
| FastAPI routes | Webhook + Respond to Webhook workflows returning JSON |
| Session auth | UI keeps the admin login; admin-only webhooks need a header token the UI holds server-side |

### Notes and open points

- **Migration path.** Moving the pipeline first is the lowest-risk start. The current UI can keep serving pages from Postgres while n8n handles scheduling and ingestion. The API webhooks can follow.
- **UI changes.** Pages that today render HTML on the server would call n8n webhooks for JSON and render in the browser (HTMX partials become small client-side templates), or a thin server keeps rendering and calls n8n.
- **Search source.** DuckDuckGo has no official API. In n8n it would be an HTTP Request against a search API, which may need another provider.
- **Secrets.** The Gemini key, Postgres credentials and webhook tokens live in n8n credentials instead of `.env`.
