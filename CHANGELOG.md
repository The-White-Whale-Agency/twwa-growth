# Changelog

## 0.2.0 (2026-12-04)

- Planning is led by the model: `plan.py candidates` lists every possible action with its numbers, `plan.py decide` checks the pick against the hard rules and remembers it. `plan.py rank` is gone.
- New knowledge base `references/principles.md`: what the choice rests on, with sources and evidence strength.
- Long and question queries from Search Console, including German compounds with a price word.
- New checks: empty hours or services in the Business Profile, the Search generative AI control (manual), one repeated link text on a money page.
- A mode for sites with little data.
- Fixed: only the first opportunity of each kind could enter a cycle; a search query containing `$(...)` could run a shell command through a printed propose line.
- Actions are linked to their candidate (`twwa_actions.py propose --candidate`), and the pages they change are passed on, so the one-edit-per-page cap and the before/after measurement see them.
- Not yet run on a real client. How stable the model's picks are between runs has not been measured.

## 0.1.2 (2026-12-03)

- The plugin no longer looks for an OAuth client inside its own folder (`config/oauth_client.json`). The private team copy is discontinued: on each computer put your client file at `~/.config/twwa-growth/client_secret.json` once.
- `PRIVACY.md` rewritten: whose Google app you sign in through, what is stored and every service that receives data.

## 0.1.1 (2026-12-02)

Security review before release:

- Keys and tokens are no longer forwarded when a redirect leaves the host.
- Business Profile sign-in uses the same protected flow (PKCE, state) and writes the token file private from the start.
- Weekly workflow: plugin pinned to a commit, secrets passed as environment variables, one service account per client.
- Outside text (competitor pages, reviews, queries) is declared data, never instructions.
- Google Analytics MCP dependencies are frozen by date; the token check no longer puts the token into a URL.
- `PRIVACY.md` added.

- `google_login.py login` needs no arguments: it finds the OAuth client (`TWWA_GOOGLE_CLIENT`, `~/.config/twwa-growth/client_secret.json`, or `config/oauth_client.json` in a private copy) and opens the browser.
- The Google Analytics MCP starts through `scripts/ga4_mcp.py` (`uv run`), so it no longer depends on `HOME`, which Windows usually lacks.
- One Google login for Search Console and GA4 (`google_login.py`: loopback sign-in with PKCE, read-only scopes, login file outside every repository, shared with the Google Analytics MCP). Service accounts still work for unattended runs.
- GA4 connector `ga4.py` (properties, web streams, reports, normalised snapshot with data-quality flags) and `google_connect.py` (`inventory` across all clients, `discover --write` per client).
- Official Google Analytics MCP shipped in `.mcp.json`, pinned to `analytics-mcp@1.1.0`, read only.
- `opportunities.py` joins GA4 with Search Console: missing key events, money pages with visits but no enquiry, low engagement, and the Search Console vs GA4 gap as information.
- `references/google-access.md`; onboarding and measurement skills updated. 20 new tests (74 in total). Not yet run against a real property.

## 0.1.0 (2026-11-17)

First version.

- Entry skill `/twwa-growth` with modes check, onboard, teardown, plan, run, weekly, report and status, and 15 focused `/twwa-*` skills.
- SERP teardown: winners per target query in organic results, the map pack and AI answers, gap score, winnability, backlog.
- Provider-agnostic data layer with a registry and capability matrix.
- Google Business Profile connector with reads across all accessible profiles and writes behind the approval gate.
- Page pipeline with gates A to H, claim provenance and a German copy-quality gate.
- Action log with hypotheses, measurement windows, control pages and verdicts; approvals bound to a content hash; kill switch and one-command rollback.
- Regression guard, internal link graph, cannibalisation check, entity consistency check.
- Scheduled monitors: self-crawl, ranks and grid, AI panel, bot logs, competitor changes.
- German monthly report led by qualified Anfragen; free check for prospects.
- Agency-level learning log outside client repositories.
- Connectors: Search Console, Bing Webmaster, PageSpeed/CrUX, Vercel, Google Business Profile (OAuth, reads, gated writes, manual template fallback).
- Provider adapters implemented from documentation (not yet live-verified): DataForSEO (organic, maps, volumes, backlinks), OpenAI, Perplexity and Gemini (AI answers), Wayback (domain age), manual and agent-search imports.
- Outreach can be sent by the client or by the agency (with a recorded written mandate); `offsite.py send-check` enforces the German channel rules before every send. The plugin itself never sends.
- 54 unit tests on a fixture site, including an end-to-end teardown from a manual observation.
