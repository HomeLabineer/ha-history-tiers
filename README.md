<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/icon-dark.svg"><img src="docs/images/icon.svg" width="96" alt=""></picture></p>
<h1 align="center">History Tiers</h1>
<p align="center">Keep the Home Assistant history that matters for years, and the noise for weeks.<br><sub>A community project, not affiliated with Home Assistant.</sub></p>
<p align="center">
<a href="https://github.com/HomeLabineer/ha-history-tiers/releases/latest"><img src="docs/images/badges/version.svg" alt="Latest version"></a>
<a href="LICENSE"><img src="docs/images/badges/license.svg" alt="License: MIT"></a>
<a href="docs/how-it-works.md#checked-home-assistant-versions"><img src="docs/images/badges/home-assistant.svg" alt="Checked on Home Assistant 2026.12 and 2027.1"></a>
<a href="https://github.com/HomeLabineer/ha-history-tiers/actions/workflows/checks.yml"><img src="https://github.com/HomeLabineer/ha-history-tiers/actions/workflows/checks.yml/badge.svg?branch=main" alt="Checks"></a>
<a href="https://ko-fi.com/homelabineer"><img src="docs/images/badges/ko-fi.svg" alt="Leave a tip on Ko-fi"></a>
</p>
<p align="center"><a href="#install">Install</a> · <a href="docs/how-it-works.md">How it works</a> · <a href="../../issues">Report a problem</a></p>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/page-dark.webp"><img src="docs/images/page.webp" alt="The History tiers page: a list of categories such as doors, heating and cameras, each with how long its history is kept"></picture>

Home Assistant keeps all detailed history for the same number of days. Keep it short, and last year's door openings are gone. Keep it long, and the database fills up with signal strengths and uptimes.

History Tiers lets you choose per category, room, device or entity: doors for 3 years, energy for 10, technical noise for 90 days. Every night it removes only what is past its time.

> **Beta, and it deletes history.** That's its job, and a deleted row only comes back from a backup. It has run in one home so far. Make sure your daily backup includes the database before you turn trimming on. [Tell us how it goes in yours.](../../issues/new?template=it_works.yml)

## What it does

- **Sorts your entities for you** into categories such as doors, climate, energy, cameras and technical noise. Move anything that belongs elsewhere.
- **Shows what would go before you save:** every row counted, per category, with each entity that loses history.
- **Starts by keeping everything.** Nothing is deleted until you choose shorter times and turn trimming on.
- **Keeps its promises.** Renaming, moving or removing something never shortens what you chose to keep. You're asked first.
- **Uses the database you have.** SQLite or MariaDB, no second database and nothing to copy.
- **Warns before the disk is full,** with a forecast of how the database grows. It never deletes to save space.
- **Only trims on checked versions.** After a Home Assistant update it waits until that version has passed [the checks](docs/how-it-works.md#checked-home-assistant-versions).

Click a picture to see it larger.

<table>
<tr>
<td align="center" width="33%"><a href="docs/images/preview.webp"><img src="docs/images/preview.webp" alt="The question before saving, with the number of rows that would be deleted per category"></a><br>What would go, before you save</td>
<td align="center" width="33%"><a href="docs/images/category.webp"><img src="docs/images/category.webp" alt="An opened category with its entities, and how big the database will be in five years"></a><br>What's in a category</td>
<td align="center" width="33%"><a href="docs/images/advanced.webp"><img src="docs/images/advanced.webp" alt="The Advanced view with groups on the left and rooms on the right"></a><br>Rooms, devices and groups in Advanced</td>
</tr>
</table>

## Install

You need Home Assistant 2026.12 or newer. It has the [Marketplace](https://www.home-assistant.io/integrations/marketplace/) built in, which used to be HACS.

1. Go to **Settings > Marketplace**, select **Add from link**, paste `https://github.com/HomeLabineer/ha-history-tiers` and select **Add**. It may ask you to connect GitHub first.
2. Open **History Tiers** in the list and select **Install**. If a setup page opens right away, close it: that's step 5.
3. Add this to `configuration.yaml`. If you already have `recorder:`, add only the second line under it, or change the number there:

   ```yaml
   recorder:
     purge_keep_days: 36500
   ```

   That's 100 years. From now on History Tiers decides what goes, and the recorder never deletes history by itself.

4. Restart Home Assistant.
5. Go to **Settings > Devices & services > Add integration** and pick **History Tiers**.

Then open **History tiers** in the sidebar, choose your keep times, look at what would go, and turn trimming on.

**Backups:** trimming runs at 3:30 AM unless you change it. Set your daily backup, database included, to finish before that. Then every trim has a full copy from minutes earlier.

## Good to know

- **Your database grows** until you choose shorter times. The page shows about how much.
- **The first count can take minutes** on a large database. The page shows how far it is.
- **Updates:** Home Assistant's monthly releases are checked during their beta week. Until a version is on the list, trimming waits and nothing is lost.
- **Before you remove it,** set `purge_keep_days` to the number of days you want. The recorder takes over again and deletes everything older than that.
- **PostgreSQL** hasn't been tested.

All the details are in [How it works](docs/how-it-works.md).

## Privacy

Everything stays in your Home Assistant. Once a day History Tiers fetches [the list of checked versions](tested) from GitHub, or every hour while your version isn't on it yet. It sends nothing about you or your home. As with any website, GitHub sees the internet address the request comes from.

## Help

- **Something's wrong?** [Open an issue](../../issues/new/choose). A diagnostics file helps: go to Settings > Devices & services > History Tiers, open the three-dot menu, and choose *Download diagnostics*. It has no names of your entities, devices or rooms, and no locations. Home Assistant adds its version, time zone and your list of custom integrations. Read it before you post it, because issues are public.
- **A security problem?** Please report it in private, see [SECURITY.md](SECURITY.md).
- **Support the project:** [leave a tip on Ko-fi](https://ko-fi.com/homelabineer). History Tiers is free either way.
- **Want to help?** Bug reports and ideas are welcome. For code, see [CONTRIBUTING.md](CONTRIBUTING.md) first. What's new is in the [changelog](CHANGELOG.md).

## Similar projects

[Recorder Studio](https://github.com/r3mcos3/recorder-studio) and [ha-recorder-tuning](https://github.com/bakerkj/ha-recorder-tuning) also give you more control over what the recorder keeps.

## Built with AI

AI wrote nearly all of History Tiers' code and text, directed by HomeLabineer and tested on a real Home Assistant.

- **Claude Opus 5.5 and 5.6** (Claude Code): design, code, tests and docs
- **Claude Fable** (Claude Code) and **Codex** (OpenAI): independent reviews of the code

## License

Copyright © 2026 HomeLabineer and contributors. [MIT](LICENSE): use, change and share it freely. It comes without any warranty.
