"""Draws the README's buttons, so none of them depends on an outside service.

Run it after changing the version in manifest.json or the lists in tested/.
"""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NARROW, WIDE = "iljtfI.,:;'|! ", "mwMW@%"


def width(text: str) -> int:
    return round(sum(3.6 if c in NARROW else 9.6 if c in WIDE else 7.4 if c.isupper() else 6.4 for c in text))


def badge(name: str, left: str, right: str, colour: str) -> None:
    a, b = width(left) + 14, width(right) + 14
    label = escape(f"{left}: {right}")

    def text(x: int, w: int, t: str) -> str:
        return f'<text x="{x + w / 2:g}" y="14" textLength="{w - 14}" lengthAdjust="spacingAndGlyphs">{escape(t)}</text>'

    (ROOT / "docs/images/badges" / f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{a + b}" height="20" viewBox="0 0 {a + b} 20" role="img" aria-label="{label}">\n'
        f'<title>{label}</title>\n<clipPath id="c"><rect width="{a + b}" height="20" rx="4"/></clipPath>\n'
        f'<g clip-path="url(#c)"><rect width="{a}" height="20" fill="#3d444d"/><rect x="{a}" width="{b}" height="20" fill="{colour}"/></g>\n'
        f'<g fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,Geneva,sans-serif" font-size="11">\n'
        f"{text(0, a, left)}\n{text(a, b, right)}\n</g>\n</svg>\n")


if __name__ == "__main__":
    version = json.loads((ROOT / "custom_components/history_tiers/manifest.json").read_text())["version"]
    line = ".".join(version.split(".")[:2])
    checked = json.loads((ROOT / f"tested/{line}.json").read_text())["versions"]
    badge("version", "version", f"{version} beta", "#b26a00")
    badge("license", "license", "MIT", "#1f7a37")
    badge("home-assistant", "Home Assistant", ", ".join(checked[-3:]), "#0b7fab")
    badge("ko-fi", "Ko-fi", "leave a tip", "#c93c37")
