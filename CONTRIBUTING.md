# Contributing

Bug reports and ideas are the biggest help. Especially useful: large databases, MariaDB, and homes with many integrations.

## The parts

| File or folder | What it is |
|---|---|
| `custom_components/history_tiers/ledger.py` | Decides every deletion. Knows nothing of Home Assistant or the database |
| `…/engine.py` | Counts and deletes, through the recorder's own queue |
| `…/manager.py` | Settings, the nightly run, notices and warnings |
| `…/kinds.py` | Sorts entities into categories |
| `…/frontend/panel.js` | The page |
| `tested/` | The Home Assistant versions that passed, per release line |
| `tests/` | The checks |

## Test

You need Docker, Python and Node. Everything runs in throwaway containers without internet, with made-up data.

```bash
sh tests/all.sh
```

| Check | What it tries |
|---|---|
| `tests/contract.sh` | Every rule once, on purpose, in a real Home Assistant. `CONTRACT_ONLY=guard` runs one part |
| `tests/fuzz.sh 1 4 40` | Random saves, moves, renames and trims in real Home Assistants, compared row by row with what was promised |
| `tests/fuzz_ledger.py 20000` | Made-up histories against the deciding part alone |
| `tests/db_size.sh` | The size figures, on a real MariaDB |
| `tests/panel.mjs` | What the page says and offers in each state |

To try a Home Assistant version that isn't on the list yet:

```bash
HA_IMAGE=ghcr.io/home-assistant/home-assistant:beta NEW_VERSION=1 sh tests/all.sh
```

GitHub does the same twice a week, for the current release and the next beta.

For a Home Assistant to click around in, with a made-up house and 400 days of history:

```bash
sh tests/house.sh
```

It says where to open it. `sh tests/house.sh stop` removes it. With `maria` it uses MariaDB instead of SQLite.

For new pictures in the README: `sh tests/house.sh sqlite 1`, then `node tests/screenshots.mjs`.

## Send a change

Open an issue first, so we can agree on it before you put work into it. By sending a change you agree that it's published under the [MIT license](LICENSE).

- Nothing may delete history that was promised. Add a check for what you fix.
- On-screen text is plain American English: short, for home users, and buttons say what happens.
- Don't put real entity names, places, addresses or keys into code, tests or issues.

## Release

1. Set the version in `manifest.json`, run `python3 tests/badges.py`, and add a section to [CHANGELOG.md](CHANGELOG.md).
2. For a new middle number, also change `RELEASE_LINE` in `const.py` and add `tested/<line>.json`.
3. Merge, tag the commit `v<version>`, push the tag, and create the GitHub release.

A new Home Assistant version needs no release: once every check passes on it, add it to the newest list in `tested/`.
If the code had to change for it, make a new release line instead: the older list must not vouch for code that doesn't work there.
