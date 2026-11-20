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

## Waiting for the user's decision

These drafts were presented to the user on 20 Nov 2026 and have not been applied yet.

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

2. **Interest profile.** Rewrite it around the practice: financial services and the public sector; AI/data regulation (AI Act, Data Act, DORA, CSSF/ECB/EBA/ESMA); enterprise adoption and ROI; data platforms and governance; vendor and competitor moves; deals. The markets "Luxembourg, France, Belgium" still need the user's confirmation.

3. **New themes.**
   - AI & Generative AI
   - Data & Analytics
   - Regulation & Supervision
   - Enterprise Adoption & Use Cases
   - Cloud & Platforms
   - Market, Deals & Competitors
   - Risk, Security & Trust
   - Other

   Option: remap the 32 existing signals to these themes.

## Next

- **Batch 3 (usefulness for proposals):**
  - Store and show the LLM's `relevance_rationale`, and add `client_implication`, `eminence_angle`, `content_type` and `entities`.
  - Topic briefs from any search or filter: cited summary, key facts, talking points, export.
  - Shareability:
    - a `/signal/<id>` permalink;
    - filters kept in the URL;
    - "Load more" instead of the 50-item cap;
    - a copy-citation button.
- **Prospects:**
  - Update the open draft instead of adding a duplicate.
  - Add an owner, a stage and notes; a "Not a fit" flag; CSV export.
  - Keywords per language, more results, an exclusion list, and removal of the "Example Logistics" placeholder.
  - Clickable `[n]` citations in proposals.
  - Tenders from TED and BOAMP.
- **Larger features:**
  - a competitor view, using the source category;
  - grouping duplicate stories ("covered by N sources");
  - links from watch signals to prospects.
- **Cleanup:**
  - Remove the Digest tab.
  - Replace the score bars with the rationale.
  - Newsletter: group by theme, draft the intro from the Overview, fix the "Nothing is sent from here" text.
  - Review: reasons for rejecting, keyboard shortcuts.
  - Max age per source, with a 7-day default; readable tier names; show the schedule's time zone; output language.
- **Housekeeping:**
  - Pin `ddgs` in `requirements.lock`. This needs `uv`; the code accepts either package.
  - Remove `project-status-oct-2026.txt`.
  - Fix the `file:///` link in the README.
  - Decide whether to move to n8n.
