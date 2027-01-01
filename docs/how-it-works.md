# How History Tiers works

The details behind the [README](../README.md), for when you want to know exactly what happens to your history.

## Keep times

- **Which rule counts:** you can give a keep time to an entity, a device, a room, an integration or a category. The most specific one wins. On a tie the longest wins, and then the group listed first.
- **Category and integration both set:** the longer time counts.
- **Technical noise** is stronger than a room or an integration once it has a time of its own. So keeping the garage for 5 years doesn't keep its signal strength for 5 years. Picking a device or an entity yourself beats noise.
- **Events and 5-minute averages** have one keep time each, for everything. Events are all the recorder keeps: the logbook's, and any other an integration or automation fires.
- **Hourly averages** (long-term statistics) are never touched.

## Categories

Entities are sorted by what Home Assistant knows about them, in this order: marked as diagnostic or configuration (noise), device class, unit, and type. The name only decides when nothing else does. What still fits nowhere takes the category of its device.

Open a category to see what's in it, and move entities or whole devices. Moves are kept per entity, follow renames, and can be undone.

## Before anything is deleted

- **You see it first.** Saving counts every row that would go and shows it per category, with every entity that loses history. Only your yes saves it. Saving never deletes: that happens at the nightly run, or when you press *Trim now*.
- **Promises:** History Tiers remembers how long it promised to keep each entity's history, and works out every deletion from today's settings or that promise, whichever is longer. Moving, renaming, removing or relabeling something never shortens a promise. Such changes are listed on the page, and stay as they were until you decide.
- **Changes during a run:** deletions still waiting stop when settings or names change.
- **A missed night** is made up for within about an hour.
- **The clock jumps** by more than two days: trimming waits a day.
- **Settings that can't be read, or that are older than the database** (a backup restored without its database): nothing is trimmed, and a notice appears.

## The recorder

- History Tiers deletes through the recorder's own queue, in the database you already have: SQLite or MariaDB. It adds no database.
- The recorder has to be set to `purge_keep_days: 36500` (100 years). Otherwise it would delete history by itself whenever History Tiers isn't loaded, such as in safe mode or after an update that breaks it. Until it's set, trimming is locked.
- If that limit is lowered later, trimming waits, the recorder's nightly cleanup is paused, and a notice says what to set. The pause is only a bridge: don't remove or disable History Tiers before the limit is right again.
- A number that goes up with every change is written to the database, as `sensor.history_tiers_settings_revision` and as the event `history_tiers_revision`. That's how a restored backup is noticed. Don't exclude both from the recorder: then nothing is trimmed.

## Checked Home Assistant versions

History Tiers uses parts of the recorder that can change with any release. So it only trims on Home Assistant versions that passed [its checks](../tests).

- Each release comes with a list of checked versions, good until a set date. A newer list is fetched from this repository once a day, or every hour while your version isn't on it yet ([tested/](../tested)). Fetching sends nothing about you or your server.
- On any other version, or when the list has run out, nothing is deleted and a notice says why. History keeps growing meanwhile, and disk warnings keep working.
- So if this project ever stops, trimming stops by itself.
- Without internet, trimming stops at the end date of the list your release came with, until you update.
- Under Advanced you can choose to trim on unchecked versions anyway. It's off by default.

## Disk space

- History is never deleted to save space. You get a warning, and decide what to keep shorter.
- **When:** two weeks ahead, when the disk is as full as you chose (80 % unless you change it), and above 95 % whatever you chose.
- **How:** as a notice under Repairs, as a message to a notify service if you pick one, and as `binary_sensor.history_tiers_space_problem` and a sensor with the days left, for your own automations.
- **The forecast counts your keep times in.** What reaches its keep time loses as much as it gains from then on, so the database levels off.
- **Deleting rows doesn't shrink the database file.** It makes room inside it, which new history uses first. To give the room back to the disk, run the action `recorder.purge` with 36500 days to keep and *Repack* on. That needs room for a second copy of the database.
- **A database on another machine:** its disk can't be seen from here, so there's no disk warning.

## Known limits

- PostgreSQL hasn't been tested.
- In databases from before mid-2022, old states can still be linked to an old `state_changed` event. Home Assistant deletes that event together with its state, so it goes at the state's keep time and isn't in the counts.
- A database that takes more than 2 minutes to answer at the start keeps History Tiers from starting until it's quicker. Nothing is trimmed meanwhile.
