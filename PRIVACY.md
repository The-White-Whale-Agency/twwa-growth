# Privacy Policy: twwa-growth

Last updated: 2 December 2026

twwa-growth is a plugin for Claude Code that runs on your own computer. This policy covers the plugin and its Google sign-in. It does not cover any website.

## Who is responsible

Lupeikin Iaroslav Sergeyevich (sole proprietor, trading as The White Whale Agency), Ernst-Bauer-Weg 16, 89075 Ulm, Germany. Email: hello@thewhitewhaleagency.com

## No server of ours

We operate no server for this plugin. When you sign in, Google sends the token to your computer. We do not receive your token or your data.

## Google data the plugin accesses

Only after you approve it on Google's sign-in screen:

| Permission | Data | Used for |
|---|---|---|
| `webmasters.readonly` (Search Console), read only | search queries, pages, clicks, impressions, positions, index status, sitemaps | search visibility reports and suggestions |
| `analytics.readonly` (Google Analytics 4), read only | account, property and data stream details; aggregated reports on pages, channels, sessions and key events | finding pages that get visits but no enquiries |

Optional and separate: the Google Business Profile feature needs its own sign-in with `business.manage`. Google's permission also allows changes. The plugin is built to change a profile only through actions you have approved. If you do not run that sign-in, none of this applies.

## Where data is stored

- The sign-in token is a file on your computer: `~/.config/twwa-growth/`. It is not encrypted by the plugin, so use disk encryption (FileVault, BitLocker) and two-step verification on your Google account.
- Reports and snapshots are saved in the folder of the website project you work on.
- If you set up the optional weekly run on GitHub, those files are processed by GitHub under your GitHub account.

## Who else receives data

- **Anthropic.** The plugin works inside Claude Code. Google data that Claude reads is sent to Anthropic and handled under the terms of your own Anthropic account. Turn off the setting that allows your data to be used for model training: https://claude.ai/settings/data-privacy-controls
- **Services you configure yourself.** If you add a search data provider (for example DataForSEO) and run a paid lookup, the target search terms you chose are sent to it. These can include terms you picked from your Search Console data.
- **Google.** Requests go to Google's APIs.

We do not sell Google user data, use it for advertising or credit decisions, or use it to train AI models.

## Limited Use

twwa-growth's use and transfer to any other app of information received from Google APIs will adhere to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

## Keeping, deleting, withdrawing

- Delete the token and withdraw access: `python3 scripts/google_login.py logout --revoke`
- Or remove the app at https://myaccount.google.com/permissions
- Reports and snapshots stay on your computer or in your repository until you delete them.

## Your rights

Under the GDPR you can ask for access, correction, deletion, restriction, portability, and you can object. Write to the address above. You can also complain to a supervisory authority; ours is Der Landesbeauftragte für den Datenschutz und die Informationsfreiheit Baden-Württemberg.

## Changes

Changes are published in this file; its history is visible in the repository.
