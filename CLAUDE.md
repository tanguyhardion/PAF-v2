# AI & Data Watch — working notes

The goal is to give the team current, sourced facts for eminence and proposals, and to spot prospects worth contacting. The product audit of 19 Nov 2026 led to a fix plan. It is being worked through in batches, and this file records where it stands.

## How to work here

- **Tests:** `.venv\Scripts\python.exe test_pipeline.py`. They are offline: fake feeds, search, pages and LLM. Add a test for every behaviour change.
- **CSS:** after adding Tailwind classes, rebuild with `npx tailwindcss@3.4.17 -c tailwind.config.js -o static/css/tailwind.css --minify` and commit the result.
- **Shared components:** use one shared component per UI element, for example `templates/macros/dates.html` for every publication date and `macros/controls.html` for dropdowns. Keep code modular, with no inline JS or CSS.
- **Database:** columns are only ever added. Use `ADDED_COLUMNS` in `aidwatch/db/base.py`, which creates nullable TEXT columns on both SQLite and Postgres. Never rebuild a table.
- **Config and sources:** do not edit `config.yaml`, the source list or the interest profile without the user's approval.
- **Before testing against real data:** back up `aidwatch.db`, and test against a copy.
- **This machine:** Python's certificate store rejects anthropic.com and technologyreview.com, while curl works. DuckDuckGo rate-limits repeated runs.

## Done

**Batch 1: dates and search sources**
- **Publication date:** the earliest credible date among the article's own date, the feed's date and the search engine's date (`parser.choose_published_date`). Each item records `date_source`, `found_at` and `found_via`.
- **Undated items:** shown as "Date unknown", with low freshness, and sorted last. Old items that reappear get a "Resurfaced" chip.
- **DuckDuckGo:** now uses news search and credits the real publisher (`aidwatch/search.py`). A result from a configured source's site gets that source's name and tier. Results from other sites are marked "Discovered" and get tier 3.
- **Caps:** at most 2 items per source in the digest. All discovered items count as one source (`aidwatch/diversity.py`).
- **Errors:** failing sources are logged as run errors, and each run stores its stats.
- **Taxonomy:** themes and industries outside the configured lists are mapped to the catch-all.
- **Admin only:** Prospects and Runs. Visitors see "Last updated" instead.

**Batch 2: source health and reviewed overviews**
- **Per-source stats:** recorded each run, and shown as a source health table on the Runs page (`aidwatch/health.py`).
- **Settings:** each source has a category, an On/Off switch, and a Test button that fetches it without AI and without storing anything.
- **Scraper:** links are judged at the address the page redirected to. A page that redirects to the site's home page counts as failed.
- **Overview:** written only from approved signals and saved as a draft. Visitors only see it once it is published. If a cited signal is no longer approved, the overview is withdrawn and cannot be published again. Runs no longer write an overview, and the default period is 7 days.

**Batch 3: usefulness for proposals**
- **Analysis:** each new signal also stores `relevance_rationale`, `client_implication`, `eminence_angle`, `content_type` (`llm.base.CONTENT_TYPES`, mapped to "Other" when outside) and `entities` (JSON list, max 8). They are optional in the schema, so a small model that omits them still works. Older signals have NULL and the UI hides those sections. Shown in the signal detail and, for the rationale, on Review cards.
- **Signal detail:** one partial (`partials/signal_detail.html`) for the modal and the `/signal/<id>` page. A rejected signal returns 404 for visitors.
- **Sharing:** `macros/share.html` `copy_button`, handled in `static/js/app.js`. The citation format is `share.citation`: "Title. Publisher, 18 Nov 2026. URL".
- **Feed:** filters live in the URL. `/items` sends `HX-Push-Url`, and `/feed` reads the same parameters; defaults are left out of the URL. Pages hold 50 items, and "Load more" requests `/items?offset=N`. The header counts come from `get_item_stats`.
- **Topic briefs** (`aidwatch/topic_brief.py`, table `topic_briefs`):
  - **Input:** the Brief button posts the feed's filters, and the brief is written from the best non-rejected signals, at most 20 in total and 3 per source.
  - **Citations:** citations to numbers the model was not given are dropped, and so are key facts without a citation.
  - **Reuse:** the same filters over the same signals reuse the stored brief; admins can Rewrite.
  - **Limit:** visitors share a limit of 10 new briefs an hour.
  - **Export:** Markdown.
  - **Rejected sources:** flagged on the brief.
- **Citations:** `aidwatch/citations.py` holds the citation helpers, now shared by the overview and briefs. `partials/cited_sources.html` holds the source list, and `static/js/pages/cited.js` the hover highlight.

**Batch 4: prospects** (20 Nov 2026)
- **Drafts:** a company has at most one open draft. A run with new strong signals rewrites it (`update_proposal`); a run with the same signals skips the AI call.
- **Follow-up:**
  - **Fields:** owner, stage (`routes/prospects.STAGES`), notes and "Not a fit", stored in the new table `prospect_companies`.
  - **Not a fit:** no more proposals for the company, and it is hidden unless the Stage filter is "Not a fit".
  - **Erasure and retention:** both cover the follow-up.
- **CSV:** `/prospects.csv` exports the shown companies. Cells that look like formulas are prefixed with `'`.
- **Citations:** `[n]` in proposal fields link to the cited signals (`with_citations`), and the card lists its sources.
- **Searches:**
  - **Languages:** `keywords_by_language` is chosen by the language of the DuckDuckGo region, with fr/de/nl defaults.
  - **Exclusions:** the `exclude` list is checked before the AI call (titles) and after it (company names).
  - **Company keys:** these now drop accents ("Société" → "societe"), so companies stored before keep their old keys.
- **Tenders** (`aidwatch/tenders.py`):
  - **Sources:** TED Search API v3 (by country, CPV and date) and BOAMP via Opendatasoft (France only, by French words).
  - **Signals:** each tender becomes a "tender" signal of its buyer, with `deadline` (an added column), industry "Public sector" and `fetch_mode` "notice".
  - **Settings:** each source has a Test button.
  - **⚠ Not verified against the live APIs.** This environment could not reach them, so the formats come from the documentation as remembered. On the first real run, check the Runs page and the Test buttons. An HTTP error shows the API's message (`net.fetch_json`).
- **Config (applied with the user's approval on 20 Nov 2026):**
  - industries Banking, Insurance, Asset management, Public sector;
  - countries LU, FR, BE, DE (GB removed with the user's approval on 20 Nov 2026);
  - placeholder target removed;
  - 10 results per search;
  - tenders on.

**Batch 5: cleanup** (21 Nov 2026)
- **Digest:** the tab, the run step, `digest.py` and its DB helpers are gone. The `digests` table is left in place.
- **Feed cards:** the three score bars are replaced by the relevance rationale (`macros/signal.html` `rationale`, shared with Review). The score tooltip in the signal detail keeps its breakdown, and its AI relevance line shows the rationale.
- **Newsletter:** the email and the Markdown export group signals by theme (`newsletter.group_by_theme`), in the editor's order with numbering through the issue. A new issue's intro is drafted from the latest published Overview that overlaps its period, without citation numbers. "Draft from the Overview" redoes it on a draft. The header text now says nothing is emailed until Send.
- **Review:**
  - **Reject reasons:** Reject opens a menu of reasons (`db.base.REJECT_REASONS`), stored in the added column `items.reject_reason`. Bulk rejection stores "low_score", and any other status clears the reason.
  - **Shortcuts:** J/K, A, R then 1–7, U, O, Esc and ? (`static/js/pages/review.js`). A shared `data-confirm` handler in `app.js` asks for confirmation.
- **Settings:**
  - **Max article age:** `max_age_days` (default 7) applies per source (`RSSSource`/`SearchQuerySource.max_age_days`; empty means the default). `max_age_hours` (48) is now only the freshness window for the recency score.
  - **Tier names:** `config.TIER_LABELS` (Primary, Established, Other) and the `tier_label` filter.
  - **Time zone:** the schedule's time zone is shown on Settings and Runs (`scheduler.schedule_timezone`).
  - **Output language:** `output_language` (`config.OUTPUT_LANGUAGES`) reaches every prompt through `{reminder}` (`llm.base.language_note`). Tags stay as configured.

**Static preview on GitHub Pages** (21 Nov 2026)
- **Build:** `aidwatch/static_site.py` renders the visitor pages through the app (TestClient) with the `static_export` template flag, then saves them as files under `--base`. Templates check `static_export` to drop htmx calls, the Brief button, the login link and relative ages.
- **Browser side:** `static/js/static-site.js` filters and sorts the Feed's cards (`data-*` attributes from `item_cards.html`) and makes cards link to `signal/<id>/`.
- **Deploy:** `.github/workflows/pages.yml` published on each push to `main`. **Off since 1 Dec 2026:** the user turned Pages off in the repository settings, and the workflow is disabled on GitHub (`gh workflow enable "GitHub Pages"` turns it back on, with Pages set to "GitHub Actions"). It builds with `--demo`: a copy of `demo/demo.db` (since 24 Nov 2026; see "Demo database"). Pages must be set to "GitHub Actions" in the repository settings.
- **Macros:** templates that import `macros/dates.html` do so `with context`, so the flag is seen.
- **Fix:** `static/css/prose.css` restores the Overview and brief text styles. They had lived in `digest.css` and were lost when the Digest was removed in Batch 5.
- **Admin view by default** (23 Nov 2026): the build logs in with throwaway credentials and also saves Review (with its Approved and Rejected tabs), Prospects and each company, Newsletter and each issue, Runs and Settings. `--visitor` (`build(admin=False)`) gives the visitor pages only.
  - **Fictional data:** without `--demo` or `--db` (and in the tests), `aidwatch/static_demo.py` adds signals to review or rejected, five companies with follow-up (one not a fit), a tender, three proposals, five runs with per-source stats, and a newsletter draft. Settings and source health show the real `config.yaml`.
  - **Nothing changes:** `static-site.js` cancels every htmx call (polling silently) and every form submit except the Feed's filters, and shows a notice (`.static-toast` in `components.css`). Links to pages that were not saved (CSV, Markdown exports, login) become `#static-missing`.

**Duplicate stories** (22 Nov 2026, `aidwatch/stories.py`)
- **Storage:** the added column `items.story_id` (a random key; NULL for a signal standing alone).
- **Matching at ingest**, after the analysis, against signals published within 7 days:
  - **Shortlist without AI:** titles share 3+ words making up 60% of the shorter title, or 2+ `entities` within 3 days. Accents and case are ignored, so one story in two languages matches.
  - **AI check:** at most 3 per signal (`SAME_STORY_PROMPT`). No answer or an error never groups.
  - The run's stats count `grouped`, shown on the Runs page.
- **Lead:** best tier, then score, then earliest date (`db.base.STORY_LEAD_ORDER`), among the signals a filter keeps. A rejected lead hands over to the next one.
- **Shown once:** `get_items(one_per_story=True)` is used by the Feed and its header counts, topic briefs and overviews. New newsletter issues use `stories.one_per_story`. Review and the static site's signal pages still list every signal.
- **UI:**
  - **Cards:** a "Covered by N sources" chip (`macros/signal.html` `coverage_chip`).
  - **Detail:** an "Also covered by" list (`partials/story_coverage.html`).
  - **Admins:** they can split a signal out, or group it with another by number or link (`/items/<id>/story/merge|split`). A story left with one signal dissolves.
- **Older signals:** `python -m aidwatch.stories --db <copy>` groups them once. It uses the AI, so run it on a backup copy first. It has not been run on real data yet.

**Navigation** (23 Nov 2026, `macros/nav.html`, one list of pages rendered three ways)
- **Header:** pills with icon and text. When they no longer fit, `static/js/nav.js` sets `.is-collapsed` on the bar and a burger opens a side menu (`#nav-drawer`, a native popover).
- **Phones (< 640px):** a floating bottom bar. With more than five pages it shows four plus "More", a popover list with the rest and Log out.
- **Review badge:** every copy has the class `nav-review-count`; `review_badge(n, oob=true)` refreshes them all.
- **More slot:** on a page from the More list, the slot shows that page's icon and label, with a small chevron next to the icon (`.bottom-nav-chevron`). Tapping it still opens the list.
- **Shape:** the header bar, bottom bar and menu rows are pills. The bottom bar is 52px tall, and the More list hides from 640px up.

**Likes, dislikes, views and the user login** (27 Nov 2026, `aidwatch/feedback.py`)
- **Roles** (`aidwatch/auth.py`): visitor, user and admin. Users log in with `USER_USERNAME` / `USER_PASSWORD` (default `user` / `user`; an empty `USER_PASSWORD` turns user logins off). The session stores `username` and `role`; admins also keep `is_admin`. `is_logged_in` and `current_username` are template globals.
  - Users can vote and log out, nothing more: admin pages still send them to the login page, which says who they are logged in as.
  - `REQUIRE_LOGIN=1` now lets users in too. In production, a weak `USER_PASSWORD` stops the start-up, like the admin's.
- **Tables:** `item_feedback` (one vote per user and signal, +1 or -1) and `item_views` (one view per viewer and signal). New tables, so nothing is rebuilt.
- **Votes:** `POST /items/<id>/vote` with `up`, `down` or `clear`; the same vote again takes it back. Visitors get 401 with `HX-Redirect` to the login page. The buttons are `partials/feedback.html`, in the signal detail.
- **Views:** counted by the detail view and the signal page, keyed `user:<name>` or `visitor:<random session key>`. The static site build counts none.
- **Shown:** `macros/signal.html` `feedback_chip` on feed and Review cards (hidden while a signal has no feedback); the detail adds "N% liked". The feed sort **Most liked** (`ITEM_SORTS["liked"]`) orders by likes minus dislikes, then score; `static-site.js` sorts by `data-net`.
- **Voting on feed cards** (27 Nov 2026): like / dislike buttons, with the view count, sit at the bottom right of each feed card (`macros/signal.html` `card_votes`). Visitors and the static site see the same buttons read-only (`readonly`, `.vote-static`); the Review cards keep `feedback_chip`. A vote just cast plays an animation (`.vote-pop`: a spring and sparks for a like, a thump and wobble for a dislike), set by the route's `just_voted`. The vote posts `place=card` and swaps just those buttons (`partials/vote_response.html`); a vote cast in the detail view opened over the Feed also refreshes the card (out-of-band swap). Clicking the buttons does not open the card: `app.js` cancels the card's request on `htmx:confirm`, because hx-trigger filters need eval, which the CSP blocks.
- **Not done yet:** real user accounts. (Votes now order the feed: see "Recommended order".)

**After the meeting of 27 Nov 2026** (1 Dec 2026; minutes in `docs/meetings/2026-11-27-compte-rendu.md`, section 7)
- **No approval step (item 1):** every collected signal is in the feed. "In the feed" means not rejected: the Overview (`briefing._pick_signals`, withdrawn only when a cited signal is rejected) and the newsletter (`db.get_feed_items`) use every non-rejected signal. Review has two tabs, In the feed and Rejected, with Reject (reasons) or Put back (stored as "approved"; old "pending" rows mean the same). The bulk action rejects feed signals below a score (`bulk_reject_below`). The Review badge and its `pending_review_count` global are gone.
- **Useful / Not useful (replaces like / dislike):** one list, `feedback.VOTE_CHOICES` (template global `vote_choices`), gives the keys, icons (`lightbulb`, `lightbulb-off`) and labels everywhere. Storage and counts are unchanged (`likes` / `dislikes`). The sort is **Most useful** (key still `liked`). The next-step flags of item 5: see "Next-step flags".
- **Prospect Watch hidden (item 8):** `config.show_prospects` (off by default; "Show in the app" in Settings). Off: `/prospects*` routes answer 404 (`context.require_prospects_shown`), the nav item (`'module': 'prospects'`) and the Run menu's Prospect choices go, and the static site saves no Prospects page. The settings stay in the form (hidden), so saving keeps them. "Daily run" is still `prospects.enabled`. Tests run on a copy of `config.yaml` with it on (`show_modules_in_test_config`).
- **Newsletter generator (item 7, `newsletter.py`):** a new issue starts with the period's top 3–5 (`TOP_CHOICES`) by `interest_score` = views + 2 × (useful − not useful), then score; a signal with more Not useful than Useful is never picked. Entries carry `pick` ("auto" or "manual"); at most `MAX_ADDED` (3) are added by hand, enforced in the editor (`newsletter-edit.js`) and on save. The editor searches the period's other signals, most interesting first. Emails and exports link each signal to `<APP_URL>/signal/<id>` and end with "Open AI & Data Watch" (`APP_URL`, else the address the admin is using).
- **Place (item 6, `aidwatch/geography.py`):** the analysis adds `geography` (added column): a country's English name, else a region (`REGIONS`), else "Global", judged from the content, then the publisher's country. `fit_geography` maps the answer onto known names. The feed's **Place** filter (`place` in the URL, also for briefs) keeps a region and its countries (`places_for`); the static site filters on `data-place`. Cards and the detail show `place_chip`. Older signals have no tag: no chip, and only "All" shows them. They have not been backfilled.

**Recommended order and clicks through** (1 Dec 2026, items 3 and 4 of the 27 Nov meeting; `aidwatch/ranking.py`)
- **Choice (the user's, 1 Dec 2026):** the stored score never changes. The team's votes and reading only change the feed's order, worked out when the feed loads.
- **Rank:** score × 0.5^(age in days / 14) + boost. Boost = 8 per net Useful vote + 4 × log2(1 + clicks through) + 1.5 × log2(1 + views), held within ±25. Age is counted from today (undated = 14 days). Constants at the top of `ranking.py`; not in Settings.
- **Sort:** "Recommended" (`feed.DEFAULT_SORT`) is the feed's default, so it is left out of the URL; Best score, Newest, Oldest and Most useful stay. `get_items(sort="recommended")` (`db.base.RANKED_SORT`) ranks every row the filter keeps in Python (`get_rank_rows`), then loads the page (`get_items_by_ids`). Briefs keep sort by score. Cards carry `data-rank` (`attach_feedback` sets `item.rank`) for the static site.
- **Clicks through (item 3):** "Read original source" and the other article links use `article_href(item)`, i.e. `/go/<id>`, which records one click per viewer (new table `item_clicks`) and redirects to the stored `http(s)` address; a rejected signal is 404 for visitors. The static site links straight to the article. The detail shows "N read the original" once someone has.
- **Tooltip:** an (i) next to Sort (`partials/recommended_tip.html`) explains it. `macros/controls.html` `info_tip` is now the one tooltip component (the score breakdown uses it too); `align="end"` opens leftwards, and spans the filter form below 768px.
- **Newsletter picks** still use `interest_score` (views and votes, not clicks).

**Next-step flags** (3 Dec 2026, item 5 of the 27 Nov meeting; `aidwatch/next_steps.py`)
- **Flags:** `NEXT_STEPS` (template global `next_steps`): "I'd write about it" (`write`, pen-line), "Worth digging into" (`dig`, telescope), "I have info" (`info`, message-square-plus). Each logged-in user (or the admin) turns each one on or off: `POST /items/<id>/step` with `step`; visitors get 401 with `HX-Redirect` to the login page.
- **Storage:** new table `item_flags` (item_id, username, flag; one row per flag set). `get_feedback_counts` adds `flags`; `attach_feedback` also sets `item.steps` ({flag: [names]}) and `my_steps`.
- **Shared:** the detail view (`partials/next_steps.html`, under the votes) has the toggle buttons and lists who flagged what. Feed and Review cards show `macros/signal.html` `steps_chip` (icons and counts, names in the tooltip); a flag set in the detail view over the feed refreshes it (out-of-band swap, `partials/next_steps_response.html`). Visitors and the static site see it read-only.
- **Feed:** the **Next step** filter (`step` in the URL, also for briefs): All, Any flag, or one flag (`steps_for`); the static site filters on `data-steps`. Each flag adds `ranking.FLAG_POINTS` (4) to the Recommended boost, and the Recommended tooltip says so.
- **Review** stays for rejecting; the votes and flags are the collaborative part the minutes asked for.

## Waiting for the user's decision

These drafts were presented to the user on 20 Nov 2026 and have not been applied yet. (The interest profile was applied on 20 Nov 2026, with the markets Luxembourg, France, Belgium and Germany; the UK was dropped later that day.)

1. **Source list.** Each address was checked with the app's own fetcher.

   | Source | Change | Status |
   |---|---|---|
   | OpenAI | → `openai.com/news/rss.xml` | ✓ |
   | McKinsey | → `mckinsey.com/insights/rss` | ✓ |
   | CSSF | → `cssf.lu/en/feed/publications/` | ✓ |
   | HBR | → `feeds.hbr.org/harvardbusiness` | ✓ |
   | EY | → `ey.com/en_gl/insights` | ✓ |
   | EUR-Lex | → `digital-strategy.ec.europa.eu/en/rss.xml` | ✓ |
   | KPMG | → `kpmg.com/xx/en/our-insights.html` | ⚠ mostly menu links; suggest Off |
   | PwC | keep | ⚠ topic pages; suggest Off |
   | Reuters | → a `site:reuters.com` news search | untested: DDG rate-limited |

   Also proposed: give sources real names (the three "AI vendor blogs" become OpenAI, Anthropic and Mistral) and set a category on each.

2. **New themes.**
   - AI & Generative AI
   - Data & Analytics
   - Regulation & Supervision
   - Enterprise Adoption & Use Cases
   - Cloud & Platforms
   - Market, Deals & Competitors
   - Risk, Security & Trust
   - Other

   Option: remap the 32 existing signals to these themes.

**Run menu** (23 Nov 2026)
- **Run now** opens a menu (`partials/run_menu.html`): News and Prospect Watch, News only, or Prospect Watch only. `POST /run` takes `jobs` (`scheduler.RUN_CHOICES`; "both" when left out, 400 otherwise).
- **The Prospect Watch switch** in Settings now only covers the daily scheduled run (`run_ingestion_job`). A manual choice always runs, including the Prospects page's own button.
- **Placement:** the menu sits outside the polled `#run-button-container`, so the 2-second refresh never closes it. `app.js` places any `[popover][data-anchor]` under its anchor.

**Demo database** (23 Nov 2026, `aidwatch/demo_db.py`)
- **Switch:** Settings, "Demo database" (`config.demo_database`, off by default). When on, every page, for visitors too, reads and writes a working copy of the committed `demo/demo.db` (`DEMO_WORKING_PATH`, default `demo/demo-working.db`, ignored by git) and shows a notice (`partials/demo_notice.html`).
- **How:** the request guard in `web/app.py` sets a ContextVar per request; `db.get_backend()` returns the demo backend while it is set. Runs start in a fresh context (`scheduler.start_run`), and the scheduler's own thread has none, so runs always write to the live database.
- **Fresh copy:** switching it on copies `demo/demo.db` again, so changes made during a demo are dropped. If the file is missing, the switch stays off and Settings says so.
- **Data (built 24 Nov 2026):** the news signals are real articles; the Prospect Watch companies are fictional.
  - 26 signals come from a real News run into a fresh SQLite file. Gemini was overloaded, so the run was stopped part way, and these signals are all from OpenAI's blog and Deloitte.
  - A Claude subagent read and analysed 23 more articles (published 10–23 Nov). Their `llm_model` is `claude/demo`.
  - **Prospect Watch is anonymised** (the repository is public): `demo/prospects.json` has 7 fictional companies, each modelled on a real event the subagent found. Names, other parties and exact figures are changed, evidence is paraphrased and links go to example.com. It holds 8 signals, 4 proposals, 2 tenders and 2 follow-ups. Some real news items about the same events (e.g. the takeover) are still in the feed.
  - The Overview text was written by Claude from the approved signals.
- **Rebuilding:** `demo/build_demo_db.py` loads and curates it all in two steps, then `--prospects demo/prospects.json` swaps in the fictional companies (its docstring has the commands). Signals scoring 60+ are approved and those under 35 relevance rejected; the script then publishes the Overview, makes a newsletter draft and adds two follow-ups. It drops the articles' full text.
- **Static site:** the GitHub Pages build uses it too (`static_site --demo`, from a copy). Its footer says the articles are real and the Prospects companies fictional.
- **Browser pane:** saving Settings from the in-app browser pane got a 403 from the cross-site check, so the switch was checked on a separate instance with the demo on in a config copy.

**Housekeeping** (22 Nov 2026)
- **DuckDuckGo package:** `ddgs` (9.16.1) replaces `duckduckgo_search` in `requirements.txt` and `requirements.lock`. The lock was recompiled with `uv`, which is now installed in `.venv`. `search.py` still falls back to the old package name.
- **Removed:** `project-status-oct-2026.txt`.
- **README:** the `config.yaml` link is now relative.

**Setup script** (23 Nov 2026)
- **`setup.cmd`:** after a clone it checks Python 3.11+ and Node, creates `.venv`, installs `requirements.lock` (falls back to `requirements.txt`), copies `.env.example` to `.env` with a random `SESSION_SECRET` from Node, checks the AI provider, then starts uvicorn on 127.0.0.1:8000. Safe to run again. Tried on a fresh clone with Python 3.13.4.
- **AI check:** `aidwatch/setup_check.py` follows `LLM_PROVIDERS`. The `.env.example` placeholder key counts as no key there, while the app itself would still try it. Ollama must answer with one of `OLLAMA_MODELS` pulled. It only warns.
- **Line endings:** `.gitattributes` keeps `*.cmd` as CRLF.

## On hold

- **Moving the backend to n8n:** put on hold by the user on 22 Nov 2026. The assessment slide is `docs/n8n-migration-risks.pptx`.

## Next

- **Larger features:**
  - a competitor view, using the source category;
  - links from watch signals to prospects.
