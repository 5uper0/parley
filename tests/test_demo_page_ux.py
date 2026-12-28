"""Demo page guards from the 2026-12-28 UX review: no layout shift, banner never hides focus."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_late_web_font_cannot_rewrap_the_page():
    css = (ROOT / "landing/public/fonts/fonts.css").read_text()
    inter = next(line for line in css.splitlines() if 'font-family:"Inter"' in line)
    assert "font-display:optional" in inter
    assert 'rel="preload" as="font"' in (ROOT / "examples/demo/index.html").read_text()


def test_focused_control_scrolls_clear_of_the_consent_banner():
    js = (ROOT / "landing/public/consent.js").read_text()
    assert js.count("scrollPaddingBottom") == 2
