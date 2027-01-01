# Changelog

Version numbers: `0.x` while History Tiers is in beta. The middle number goes up for a release with
new features, the last one for fixes only.

## 0.2.0 (2027-01-01)

Checked on Home Assistant 2026.12 and 2027.1 (beta).

- Ready for Home Assistant 2027.1, which handles a failed save differently. With a full disk, History Tiers
  would have stopped halfway through saving there. Now it tells you, and notices at the next start, as before.
- 0.1.4 doesn't trim on Home Assistant 2027.1. Update to this version first.

## 0.1.4 (2026-12-28)

First public release. Checked on Home Assistant 2026.12.

- Keep times per category, integration, room, device or entity, on a page of its own.
- A count of everything that would go, before you save.
- Nightly trimming, off until you turn it on.
- Disk warnings and a forecast of how the database grows.
- A diagnostics file for problem reports, without names or locations.
