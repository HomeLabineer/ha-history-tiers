"""Constants for History Tiers."""

DOMAIN = "history_tiers"
PANEL_URL = "history-tiers"
STORE_KEY = DOMAIN
STORE_VERSION = 1
WRITING = f"{DOMAIN}_writing"  # one lock for every manager: a write the old one started lands before the next one reads
TESTED = ("2026.12", "2027.1")  # Home Assistant versions all checks in tests/ passed on when this was released: the recorder code used is private
TESTED_UNTIL = "2027-03-01"  # ...good until this day. After it only the project's list (TESTED_URL) counts: a dead man's switch
RELEASE_LINE = "0.3"  # each release line has its own list, so a fix in a later release never vouches for an older one
TESTED_URL = f"https://raw.githubusercontent.com/HomeLabineer/ha-history-tiers/main/tested/{RELEASE_LINE}.json"

# How specific a member is. The most specific match decides; on a tie the longest keep time wins.
# Noise is stronger than a room or an integration, so "keep the garage 5 years" does not keep its signal strength.
LEVELS = {"entity": 6, "device": 4, "area": 3, "integration": 2, "kind": 2}  # no patterns or domains
NOISE_LEVEL = 3.5
REVISION_EVENT = f"{DOMAIN}_revision"  # the same number as an event: it can't be renamed, disabled or left out by an entity filter
REVISION_AGAIN = f"{DOMAIN}_revision_again"  # the revision sensor writes its number again, so the database always has a recent row
FOREVER_DAYS = 36500  # 100 years: what purge_keep_days must be before anything can be trimmed

# A warning only: the disk this full, in percent. Nothing is cut
DEFAULT_SPACE = {"percent": 80, "alert_to": ""}

DEFAULT_POLICY = {  # everything as long as the recorder's limit has to be, until a person picks something shorter
    "enabled": False,
    "time": "03:30",
    "default_days": FOREVER_DAYS,
    "events_days": FOREVER_DAYS,
    "stats_days": FOREVER_DAYS,
    "groups": [],
    "trim_untested": False,  # trim on a Home Assistant version the project's checks haven't passed on (Advanced, off)
}
