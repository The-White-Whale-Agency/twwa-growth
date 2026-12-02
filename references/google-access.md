# Google access: Search Console and GA4

One agency Google login sees every client that has added it as a user. The client keeps the data and the ownership; the agency is a guest with read access. Nothing here needs the client's password or a login on the client's computer.

## What you get

| Source | Tool | Used for |
|---|---|---|
| Search Console | `gsc.py snapshot` | queries, pages, positions, index status, sitemaps |
| GA4 | `ga4.py snapshot` | organic landing pages with sessions, engagement and key events, channel mix, key events by name |
| Both | `opportunities.py detect` | striking-distance queries, CTR outliers, cannibalisation (GSC) and money pages without enquiries, low engagement, missing key events, GSC vs GA4 gap (GA4) |
| GA4, interactive | official Google Analytics MCP (`analytics-mcp`, shipped in `.mcp.json`) | free questions to the property: `get_account_summaries`, `run_report`, `run_realtime_report`, `run_funnel_report`, `run_conversions_report`, custom dimensions and metrics. Read only (no `--allow-write`) |

The MCP loads with the plugin once `twwa-growth` is installed (tool names start with `mcp__plugin_twwa-growth_analytics-mcp__`); it needs `uvx` (installed with `uv`) and the login file. The entry skill and the plan and measure skills tell the agent when to use it.

The scripts feed measurement and the weekly run (they work unattended and write snapshots); the MCP is for exploring a property by hand ("which landing pages bring calls, split by device"). Both read the same login file.

## One-time agency setup

`python3 scripts/google_login.py setup` prints the steps. Short version: one Google Cloud project owned by the agency with the Search Console API, Analytics Data API and Analytics Admin API enabled; an OAuth consent screen with the agency account as test user (status "Testing" works without any verification but expires the login every 7 days: run `login` again weekly; "In production" removes the expiry but Google may ask for verification, which you can skip for your own account); an OAuth client of type **Desktop app** (a "Web application" client does not work). `google_login.py status` shows how old the login is. Then:

```
python3 scripts/google_login.py login
python3 scripts/google_login.py status
python3 scripts/google_connect.py inventory
```

`login` needs no arguments. It takes the OAuth client from `--client-json`, else `TWWA_GOOGLE_CLIENT`, else `~/.config/twwa-growth/client_secret.json`, else `config/oauth_client.json` inside the plugin, and opens the browser. On every further computer the whole setup is: put the client file in that folder once, run `login` (Windows: `py` instead of `python3`).

The client file is not part of this repository: Google's API terms (4.b.1) say developer credentials may not be embedded in open source projects. `config/oauth_client.json` is ignored by git and meant for a private copy of the plugin handed to your own users. Google advises against committing a client to any repository, private ones included; a private copy is a deliberate trade for convenience. An unverified app is limited to 100 users and shows the "unverified app" screen.

The login file is `~/.config/twwa-growth/google-credentials.json` (mode 600, override with `TWWA_GOOGLE_CREDENTIALS`). It is a standard authorized-user file, which is why the Google Analytics MCP can use it unchanged. It never lives in a repository. Scopes are `webmasters.readonly` and `analytics.readonly`; the plugin cannot change anything in Google through them.

## Per client (client side, once)

1. Search Console: Settings, Users and permissions, Add user. The agency Google account, permission "Full" (or "Restricted", enough for reading; URL inspection needs Full).
2. GA4: Admin, Property access management, add the agency Google account as "Viewer". Account-level access covers every property below it.

When the client is not in Search Console or GA4 at all, they create the property under their own Google account first and then add the agency; the plugin never creates a property in the agency's name. In a client repo:

```
python3 scripts/google_connect.py discover --write
python3 scripts/gsc.py snapshot
python3 scripts/ga4.py snapshot
python3 scripts/opportunities.py detect
```

`discover` matches `config.site.url` to the Search Console property (a domain property wins over a URL-prefix one) and to the GA4 property that has a web stream on that host, and writes `connectors.gsc.property` and `connectors.ga4.property`. If a client is not found, the output names the access to request. An ambiguous match is never written.

## Unattended runs

Weekly routines and CI cannot do a browser sign-in. Use a service account from the same Cloud project, one per client (the key sits in that client's repository, so it must open nothing else): create it, add its e-mail to the client's Search Console property and GA4 property exactly like a person, store the key JSON as the secret `GOOGLE_APPLICATION_CREDENTIALS_JSON` (the weekly template already reads it). Service-account logins do not expire. The same key works for `gsc.py` and `ga4.py`; the MCP needs it as `GOOGLE_APPLICATION_CREDENTIALS` too.

## Reading the numbers

- Search Console lags 2 to 3 days; both snapshots use the same window ending 3 days before today.
- GA4 counts fewer visits than Search Console counts clicks whenever visitors decline consent (usual in Germany). `tracking_gap` reports that gap as information, never as a task; read GA4 as direction, Search Console as demand.
- GA4 can hide small groups (`data_flags.thresholded`) and fold rare rows into "(other)" (`data_flags.other_row`). Both flags are in the snapshot; a flagged number is a floor, not an exact count.
- Key events exist only when someone set them up. A property with zero key events produces a `tracking_fix` finding first: nothing else GA4 says about conversions is meaningful until it is fixed.
- Money pages are `config.site.money_pages`. Only those are checked for "visits without an enquiry"; blog and info pages are not expected to convert.

## Legal and privacy notes

- Access rests on the client's permission: the client adds the agency's Google account, and can remove it at any time. Do not use a login the client did not grant.
- Reading a client's Search Console and GA4 for the client is processing on the client's behalf: have the processing agreement (Art. 28 DSGVO) in place first. GA4 itself needs the client's consent banner and settings; the plugin does not install or change tracking.
- Snapshots hold aggregates (pages, queries, counts), no user-level data, and live in the client's private repository.
- The login file is not encrypted by the plugin. Every computer that signs in needs disk encryption (FileVault, BitLocker), and the Google account needs two-step verification: one login opens every client.
- Keep the OAuth client JSON and the login file out of every repository and out of chat. The `.gitignore` of this repository blocks the common names. A Desktop client secret is not confidential by Google's own definition, but treat it as private anyway.
- The official Google Analytics MCP is Apache-2.0 software by Google, run from PyPI and not redistributed here. This is a description, not legal advice.

## Limits and honesty

Verified live (2026-12-01, one agency site): sign-in, `inventory`, `discover --write`, `gsc.py snapshot`, `ga4.py snapshot` and the GA4 detectors on real data. Not yet verified: the Google Analytics MCP running inside an installed plugin, a service-account login, and the GitHub Actions weekly run. Treat those as unverified until their first successful run, like the provider adapters in `DECISIONS.md`.
