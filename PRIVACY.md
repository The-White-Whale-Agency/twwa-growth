# Privacy Policy: twwa-growth

Last updated: 3 December 2026

twwa-growth is a plugin for Claude Code that runs on your own computer. This policy covers the plugin and its Google sign-in. It does not cover any website.

## Who is responsible

Lupeikin Iaroslav Sergeyevich (sole proprietor, trading as The White Whale Agency), Ernst-Bauer-Weg 16, 89075 Ulm, Germany. Email: hello@thewhitewhaleagency.com

## In short

- We run no server for this plugin. The plugin sends us no tokens, no data and no usage statistics.
- Google access is optional. Search Console and Analytics are read only.
- Your sign-in stays on your computer.
- What Claude reads while working for you is processed by Anthropic under your own account.

## Signing in to Google

The plugin ships no Google credentials. You sign in through a Google OAuth client of the type "Desktop app": one you create in your own Google Cloud project, or one the person who set up your installation gave you.

Your browser opens Google's sign-in page. The answer comes back to a temporary listener on your own computer (`127.0.0.1`), which stops after the sign-in. Your computer then gets the token directly from Google. Your Google password never reaches the plugin.

If you use a client from our Google Cloud project, Google shows us the project's overall usage figures, such as request and error counts. It does not show us your token or your reports.

## Google data the plugin accesses

Only after you approve it on Google's sign-in screen:

| Permission | Data | Used for |
|---|---|---|
| `webmasters.readonly` (Search Console), read only | properties, search queries, pages, clicks, impressions, positions, index status, sitemaps | search visibility reports and suggestions |
| `analytics.readonly` (Google Analytics 4), read only | account, property and data stream details, reports such as pages, channels, sessions and key events | finding pages that get visits but no enquiries |

The plugin includes Google's official Analytics server (MCP) so that Claude can run further read-only reports with the same sign-in.

**Google Business Profile** is separate and optional, with its own sign-in for `business.manage`. This permission also allows changes. The plugin is built to change a profile only through actions you have approved. It reads profile details, performance figures, search keywords, posts, media and reviews. Of the reviews it keeps counts, ratings, dates and review IDs, not reviewer names or review texts.

## Where data is stored

- Sign-in tokens are files in `~/.config/twwa-growth/` on your computer (on Windows `%USERPROFILE%\.config\twwa-growth\`). The plugin does not encrypt them. Use disk encryption (FileVault, BitLocker) and two-step verification on your Google account.
- Reports and snapshots are saved in the folder of the website project you work on.
- The lead log in that folder refuses names, email addresses, phone numbers and message texts.

## Who else receives data

**Anthropic.** The plugin works inside Claude Code. Google data that Claude reads is sent to Anthropic and handled under the terms of your own Anthropic account. Turn off the setting that allows your data to be used for model training: https://claude.ai/settings/data-privacy-controls

**Google.** Sign-in and data requests go to Google.

**Other services.** These are contacted only for the feature concerned. Most need a key or a setting from you:

| Service | What it receives |
|---|---|
| DataForSEO, OpenAI, Google Gemini, Perplexity (search and AI answer lookups) | the search terms or questions being checked, with the town or region. Terms can include ones you picked from your Search Console data |
| Bing Webmaster Tools, IndexNow | your site and page addresses |
| Google PageSpeed Insights and Chrome UX Report | the addresses of the pages being measured |
| Vercel | requests for your own project's web analytics |
| Internet Archive (Wayback Machine) | a domain name, to look up its first archived date |
| Websites being analysed (yours and competitors') | ordinary page requests from your computer, identified as twwa-growth |
| GitHub, only if you set up the weekly run | the project files and the secrets you add there, under your GitHub account |

The Google Analytics server is downloaded from the Python package index (PyPI) when it first starts.

## What we never do

We do not sell Google user data, use it for advertising or credit decisions, or use it to train AI models.

## Limited Use

twwa-growth's use and transfer to any other app of information received from Google APIs will adhere to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

## Using it on someone else's data

If you read a client's Search Console, Analytics or Business Profile, you need the client's permission and any data processing agreement the law requires. Where we do this for our own clients, we act on their instructions (Art. 28 GDPR) to perform our agreement with them (Art. 6(1)(b) GDPR). The client can remove our access at any time.

## Keeping, deleting, withdrawing

- Search Console and Analytics: `python3 scripts/google_login.py logout --revoke` deletes the token and withdraws access.
- Business Profile: delete `google-token.json` in the folder above and remove the app at https://myaccount.google.com/permissions
- You can remove any access at that same Google page.
- Reports and snapshots stay on your computer or in your repository until you delete them.
- If you email us, we keep your message as long as needed to answer it and to meet legal retention duties.

## Your rights

Under the GDPR you can ask for access, correction, deletion, restriction, portability, and you can object. Write to the address above. You can also complain to a supervisory authority; ours is Der Landesbeauftragte für den Datenschutz und die Informationsfreiheit Baden-Württemberg.

## Changes

Changes are published in this file; its history is visible in the repository.
