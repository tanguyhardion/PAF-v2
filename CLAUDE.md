# AI & Data Watch: working notes

The goal: give the team current, sourced facts for eminence and proposals, and spot prospects worth contacting.
The app is a **toolbox** of tools (`aidwatch/modules.py`): News Watch, and Prospect Watch (hidden for now).

## Rules

- **Keep this file short.** Only key facts, rules and decisions that the code doesn't show. Be concise and direct. No changelogs: git has the history.
- **Tests:** `.venv\Scripts\python.exe test_pipeline.py` (offline: fake feeds, search, pages and LLM). Add a test for every behaviour change.
- **CSS:** after adding Tailwind classes, run `npx tailwindcss@3.4.17 -c tailwind.config.js -o static/css/tailwind.css --minify` and commit the result.
- **UI:** one shared component per element (e.g. `macros/dates.html` for dates, `macros/controls.html` for dropdowns and `info_tip`). Modular code, no inline JS (the CSP blocks it: use `data-confirm`, `data-busy-label` and the like in `static/js/app.js`) or CSS.
- **No explanatory blurbs in the UI** (what roles can do, how the app is built…). Sample content only ever lives in the demo database.
- **No movement on hover**, anywhere: no translate on X or Y. Hover changes colours, shadows or opacity only. A hovered tile keeps its gradient.
- **Database:** only add columns (`ADDED_COLUMNS` in `aidwatch/db/base.py`) or new tables. Never rebuild a table.
- **Config:** don't edit `config.yaml`, the source list or the interest profile without the user's approval. Keep `config.yaml` out of commits.
- **Real data:** back up `aidwatch.db` and test on a copy.
- **This machine:** Python's certificate store rejects anthropic.com and technologyreview.com (curl works). DuckDuckGo rate-limits repeated runs.

## Decisions

- **Toolbox (3 Dec 2026):** `/` is the toolbox home with a tile per tool. The header has the logo (home), a tool switcher, and that tool's pages. The Overview is `/overview`, and old `/?id=N` links redirect there.
- **Prospect Watch is hidden from everyone, admins included,** until the manager has spoken with Nico and Cédric (27 Nov meeting). Settings › "Show in the toolbox" (`config.show_prospects`, off by default) brings it back. It is credited to Mathis.
- **No approval step:** every collected signal is in the feed unless rejected. Review is for rejecting only.
- **Feed order:** the stored score never changes. "Recommended" (the default) ranks on read: score fading with age, plus votes, flags, clicks and views (`aidwatch/ranking.py`).
- **Roles:** visitor, user (`USER_USERNAME`/`USER_PASSWORD`, default `user`/`user`) and admin. Users can vote and flag next steps, nothing else.
- **Demo database:** `demo/demo.db`, switched on in Settings. The articles are real; the Prospect companies are fictional, because the repository is public. Rebuild it with `demo/build_demo_db.py`.
- **GitHub Pages:** off since 1 Dec 2026, and the workflow is disabled. `aidwatch/static_site.py` still builds the read-only site.
- **n8n migration:** on hold (22 Nov 2026).

## Not verified yet

- Tenders (TED, BOAMP): built from the documentation, never run against the live APIs. Check Runs and the Test buttons on the first real run.
- Story grouping (`python -m aidwatch.stories --db <copy>`) and place tags have not been backfilled on real data.

## Waiting for the user

- Source list fixes proposed on 20 Nov 2026 (OpenAI, McKinsey, CSSF, HBR, EY and EUR-Lex feeds; KPMG and PwC Off; Reuters by search), plus real source names and categories.
- New theme list (AI & GenAI, Data & Analytics, Regulation & Supervision, Enterprise Adoption, Cloud & Platforms, Market & Deals, Risk & Security, Other), and whether to remap old signals.

## Next

- A competitor view, using the source category.
- Links from watch signals to prospects.
