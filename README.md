# AI & Data Watch (AI&D Watch)

Turn market and tech intelligence into searchable knowledge ready for review.

## Features
- **Deterministic Pre-Parsing:** Canonical URL normalization (stripping UTM tracking params), a max article age per source (7 days by default; freshness scoring falls over 48 hours), and boilerplate-free body text extraction via `trafilatura`.
- **Search & RSS Ingestion:** RSS feeds (`feedparser`) and free DuckDuckGo keyword queries (`duckduckgo_search`).
- **Modular LLM Providers (Gemini → Ollama):** `aidwatch/llm/` holds one connector per backend behind a shared `LLMProvider` interface. Gemini (`langchain-google-genai`) is used by default and steps through 12 models on rate limits or quota errors:
  `gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-3.7-flash` -> `gemini-3.6-flash` -> `gemini-3-flash-preview` -> `gemini-2.5-pro` -> `gemini-3.1-flash-lite` -> `gemini-3.5-flash-lite` -> `gemini-2.5-flash` -> `gemini-2.5-flash-lite` -> `gemma-4-31b-it` -> `gemma-4-26b-a4b-it`.
  If every Gemini model fails (or no `GEMINI_API_KEY` is set), it falls back to local models served by [Ollama](https://ollama.com) (`langchain-ollama`). Order and models are set via `LLM_PROVIDERS`, `OLLAMA_BASE_URL` and `OLLAMA_MODELS` (`OLLAMA_NUM_CTX` sets the local context window, 8192 tokens by default). To add a backend, subclass `LLMProvider` and register it in `PROVIDERS`.
- **Structured Output Synthesis:** LangChain `with_structured_output` against a Pydantic schema for title, summary, theme, industry, and relevance scoring (0-100) with 1 retry on malformed output. For proposals, each signal also gets why it is relevant, what it means for clients, an eminence angle (a point of view to publish), its kind (news, regulation, report, deal…) and the organisations it mentions. A signal's detail view shows them; each mentioned organisation links to every signal about it.
- **Weighted 0-100 Scoring:** Source Tier + LLM Relevance + Recency with transparent breakdown display in the UI.
- **SQLite + FTS5:** High-performance local search engine.
- **Overview (home page):** The home page (`/`) is one AI-written article that sums up everything collected over the latest day, the last 7 or the last 30 days. Signals are grouped by theme (at most 8 per source, so one prolific source cannot fill it), the model writes a paragraph per theme, and every fact carries a numbered citation that opens the original article; the cited sources are listed beside the text. One is written after each run that brings new signals, and admins can write one for any period. Overviews are kept, so earlier ones stay readable. The full signal feed is on **Feed** (`/feed`).
- **Minimal UI:** HTMX + Tailwind CSS interface with live filters (Theme, Industry, Score, Keywords) and manual "Run Now" trigger. Filters are kept in the address, so a filtered view can be bookmarked or sent; the list loads 50 signals at a time (**Load more**).
- **Sharing:** every signal has its own page (`/signal/<id>`). **Copy citation** copies "Title. Publisher, 18 Nov 2026. URL" for a proposal or slide; **Copy link** copies the signal's address.
- **Topic briefs:** on the feed, search or filter, then hit **Brief**. The AI writes a summary, key facts and talking points from the best signals shown (at most 3 per source), each citing its numbered sources; a key fact without a source is dropped. Briefs are kept at `/briefs/<id>`, can be copied or downloaded as Markdown with their citations, and the same filters over the same signals reuse the stored brief. Anyone who can read the feed can write one; visitors share a limit of 10 new briefs an hour.
- **Visitor, User & Admin Roles:** Anyone can browse the feed and the overview without logging in (unless `REQUIRE_LOGIN=1`). Logging in as a user (`USER_USERNAME` / `USER_PASSWORD`, default `user` / `user`) lets you like and dislike signals; leave `USER_PASSWORD` empty to turn user logins off. Logging in as admin (`ADMIN_USERNAME` / `ADMIN_PASSWORD`, default `admin` / `admin`) also unlocks "Run Now", Review, Settings and the other admin pages, and can vote too. Set `SESSION_SECRET` so sessions survive restarts.
- **Likes, dislikes and views:** a signal's detail view has Like and Dislike buttons (one vote per user; pressing the same one again takes it back) and counts one view per viewer. Feed and Review cards show the counts, the detail view shows the share of likes, and the feed has a **Most liked** sort (likes minus dislikes, then score). Visitors see the counts and a link to log in. See `aidwatch/feedback.py`.
- **Review Workflow (admin only):** Every new signal starts as *pending*. On the **Review** page (or in a signal's detail view) an admin approves or rejects it and can correct its theme and industry; the AI's original tags are kept and shown next to a manual change. A bulk action rejects pending signals below a score or approves those at or above it. Rejected signals leave the feed. The header shows how many signals are waiting, and admins see each signal's status on the feed.
- **Newsletter (admin only):** On the **Newsletter** page, create an issue for a date range. It starts with every approved signal of the period; reorder, remove or re-add signals, reword titles and summaries, add an introduction, and save it as a draft. Preview it, export it as Markdown or email-ready HTML, and mark it as final. A final issue can be emailed to the recipients listed in Settings over SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` in `.env`): send yourself a test first, then send it once. Each recipient gets their own message, and a sent issue is kept as a read-only record of who received it. Nothing is sent automatically.
- **No external assets:** Tailwind CSS, htmx, Lucide and the Geist fonts are served from `static/`, so the UI works without internet access.

- **Prospect Watch (admin only):** Monitors companies in chosen industries and countries, plus a list of watched companies, through news search and company feeds. The LLM turns relevant items into need signals (funding, M&A, leadership change, expansion…) and drafts project proposals matched to your service lines. Proposals wait on the **Prospects** page for approval, can be exported as Markdown, and are never sent automatically. See [Prospect Watch](#prospect-watch).

---

## Quick Start

### Windows: one script
After cloning, run `setup.cmd` from the repository folder, or double-click it. It needs Python 3.11 or newer (3.13 matches `requirements.lock`) and Node, and an internet connection for the install. In order, it:

1. checks Python and Node;
2. creates `.venv`;
3. installs the pinned versions from `requirements.lock`, falling back to `requirements.txt`;
4. copies `.env.example` to `.env` and writes a random `SESSION_SECRET` with Node;
5. says which AI provider is ready (`python -m aidwatch.setup_check`): Gemini with a real key, or Ollama answering with a configured model;
6. starts the app at `http://127.0.0.1:8000`.

Running it again skips what is done. It never overwrites `.env`, `config.yaml` or the database. A fresh clone has no `aidwatch.db`, so the app starts empty until the first run.

Or by hand:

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
USER_USERNAME=user
USER_PASSWORD=user
SESSION_SECRET=a-long-random-string
DATABASE_PATH=aidwatch.db
CONFIG_PATH=config.yaml
```

Customize [config.yaml](config.yaml) to configure:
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

## Prospect Watch

Enable it in **Settings → Prospect Watch** (or the `prospects` section of `config.yaml`):

| Setting | Meaning |
|---|---|
| Countries | ISO codes (`LU, FR, BE, DE`). Used for discovery searches, the news region and tenders |
| Signal keywords / by language | Words added to every search. A country's searches use the keywords of its news language (`fr \| investissement OR rachat`); English and unlisted languages use the default line |
| Industries to discover | Each industry is searched in each country to find new companies |
| Watched companies | `Name \| website \| industry \| country \| feed URLs` — always monitored |
| Exclusions | Companies or words to ignore (competitors, our own firm, "webinar"). Checked before any AI call |
| Service lines | `Name \| description` — proposals are matched to these |
| Results / lookback / min. confidence / retention | News results per search, news window, signal threshold for proposals, days before data is purged |
| Public tenders | TED (EU tenders, by CPV code) and BOAMP (France, by French words) for buyers in the countries above. Each source has a **Test** button that reads it now, without AI |

It runs after the daily news ingestion, or on demand with **Run Prospect Watch**. Each run appears on the Runs page.

- **One draft per company.** A run with new strong signals rewrites the company's open draft instead of adding another; a run with nothing new leaves it alone (no AI call).
- **Follow-up.** On a company page, set an owner, a stage (New → Won/Lost) and notes. **Not a fit** stops proposals for it and hides it from the default list (the Stage filter shows it again).
- **Tenders.** An open tender becomes a "tender" signal of its buyer, with its response deadline; open tenders are listed on the Prospects page, soonest deadline first.
- **Citations.** `[n]` in a proposal links to the signal it cites; the card lists its sources.
- **CSV export.** **Export CSV** downloads the companies shown, with heat, signals, stage, owner, notes and latest proposal.

### Compliance guardrails

Built for EU/French rules (GDPR, CNIL guidance on prospecting and web scraping, the text-and-data-mining opt-out of the DSM Directive / CPI L.122-5-3):

- **Companies, not people.** The LLM is told to refer to people by role only; no contact details are collected.
- **Public pages, used politely.** `robots.txt` is honoured, pages declaring a TDM reservation (`tdm-reservation` meta) are not read in full (only the search snippet), fetches are identified and rate-limited, nothing behind a login or paywall is accessed.
- **Summarise and link.** Only the summary, a short quote (≤300 chars) and the source link are stored, never the article text.
- **Retention and erasure.** Data older than `retention_days` is purged at each run, and follow-up notes once the company has no signal left; *Erase company data* on a company page handles objection requests, notes included. Keep notes about people to their role.
- **Human in the loop.** Proposals are drafts; check sources before any outreach and include an opt-out in every message.
- **LLM data.** The free Gemini tier may use prompts to improve Google's products. Use a paid tier or set `LLM_PROVIDERS=ollama` for prospect data.

This is not legal advice; have counsel review before production use, especially outside the EU.

---

## Deploying to a server

The repo ships a `Dockerfile` (non-root user, health check, pinned dependencies from `requirements.lock`) and an example `docker-compose.yml`.

```bash
cp .env.example .env      # then fill it in, see below
docker compose up -d --build
```

Minimum `.env` for a server:

```env
APP_ENV=production
SESSION_SECRET=<output of: python -c "import secrets; print(secrets.token_urlsafe(48))">
ADMIN_USERNAME=<not admin>
ADMIN_PASSWORD=<12 characters or more>
GEMINI_API_KEY=...
REQUIRE_LOGIN=1                 # if the feed must not be readable without logging in
SCHEDULE_TIMEZONE=Europe/Paris
```

What to know:

- **Put it behind an HTTPS reverse proxy.** The container speaks plain HTTP on port 8000 and trusts the proxy's forwarded headers, so it must not be reachable directly. With `APP_ENV=production` the session cookie is only sent over HTTPS. The proxy should forward the original `Host` header; if it cannot, list the public host name in `ALLOWED_HOSTS`, otherwise form posts are refused as cross-site.
- **Start-up checks.** In production the app refuses to start while `SESSION_SECRET` or `ADMIN_PASSWORD` is weak or left at its default.
- **Data lives in `/data`.** The SQLite database and the editable `config.yaml` (copied there on first start) are in that volume: back it up. `docker-compose.yml` sets both paths itself, so `DATABASE_PATH` and `CONFIG_PATH` in `.env` are ignored there. Set `DATABASE_URL` to use PostgreSQL instead; `config.yaml` stays in the volume either way. In production an unreachable PostgreSQL is an error (the app does not start, a run fails); only outside production does the app fall back to SQLite.
- **One instance only.** The scheduler and the "one run at a time" lock are in the app's memory. Do not run several workers or replicas, or the daily run happens once per copy.
- **Health check:** `GET /healthz` returns 200 when the app and its database answer.
- **Outbound access needed:** the configured news sources, DuckDuckGo, `generativelanguage.googleapis.com` (Gemini) and the SMTP relay. Set `HTTPS_PROXY` / `NO_PROXY` if traffic goes through a company proxy.
- **Protections built in:** form posts from other sites are refused, five wrong passwords block that address for 15 minutes, article text shown on pages cannot inject markup, and pages carry a content security policy.
- **The proxy must send `X-Forwarded-For`.** Wrong passwords are counted per visitor address, taken from the entry the proxy adds. Without that header every visitor counts as the proxy, and five wrong passwords from anyone block all logins for 15 minutes. If the proxy's address is fixed, set `FORWARDED_ALLOW_IPS` to it.
- **Article links stay on the public internet.** Links found in feeds and search results are not read when they point to an internal address, so a feed cannot make the server publish a page from the company network. Set `ALLOW_INTERNAL_URLS=1` to watch an intranet source. Every download has a time limit, so a source that stops answering cannot block the daily run.
- **Not included:** company single sign-on (there is one shared admin account) and multi-user roles.

To update the pinned versions after changing `requirements.txt`:

```bash
uv pip compile requirements.txt -o requirements.lock --python-version 3.13
```

---

## Static preview on GitHub Pages

`.github/workflows/pages.yml` publishes a read-only copy of the visitor pages on every push to `main`: the Overview, the Feed and each signal's page. It runs without the Python backend, so there is no login, no runs, no review, no briefs and no prospects. The Feed's filters still work, in the browser (`static/js/static-site.js`), and cards open the signal's page instead of the detail view.

- **One-time setup:** in the repository, Settings > Pages > Build and deployment > Source: **GitHub Actions**.
- **Data:** fictional demo signals and one overview (`aidwatch/static_site.py`), so nothing from the real database is made public.
- **Build it yourself:** `python -m aidwatch.static_site --out _site --base /PAF-v2/`. Add `--db copy-of-aidwatch.db` to publish a snapshot of real data instead. Only signals that were not rejected and published overviews are included. Use a copy of the database, as the build adds any missing columns.

## Changing the UI styles

Styles and scripts are plain files, loaded by `templates/base.html`:

| File | What it holds |
|---|---|
| `static/css/base.css` | Fonts, theme tokens (light/dark colors), page chrome, shared animations |
| `static/css/components.css` | Cards, chips, score visuals, tabs and sliding pills, text fields, the sticky action bar |
| `static/css/controls.css` | Form controls: the dropdown, date and time pickers, number steppers, sliders, checkboxes |
| `static/css/prose.css`, `static/css/pages.css` | Overview and brief text with citations; page-specific rules |
| `static/js/app.js` | App-wide behavior: pills, theme toggle, icons, Run now refresh, `data-autosubmit` |
| `static/js/controls.js` | Upgrades native form controls into the styled ones (see `templates/macros/controls.html`) |
| `static/js/pages/*.js` | One script per page that needs one |

Use the `dropdown` macro from `templates/macros/controls.html` for any new select, so every dropdown looks and behaves the same.

The stylesheet `static/css/tailwind.css` is built from the Tailwind classes used in `templates/`, `aidwatch/` and `static/js/`. After adding or changing Tailwind classes, rebuild it (needs Node.js) and commit the result:

```bash
npx tailwindcss@3 -c tailwind.config.js -o static/css/tailwind.css --minify
```

A class that is not in the built file has no effect, so rebuild whenever a new one does not show up.

---

## Verification & Testing
Run the offline verification test suite:
```bash
pip install -r requirements-dev.txt
python test_pipeline.py
```
The same script runs on every pull request (`.github/workflows/ci.yml`). The container image is not built there: build it by hand with `docker build -t aidwatch .` or `docker compose up -d --build`.

