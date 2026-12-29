"""Demo page guards from the 2026-12-28 UX review: no layout shift, banner never hides focus."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_late_web_font_cannot_rewrap_the_page():
    css = (ROOT / "landing/public/fonts/fonts.css").read_text()
    inter = next(line for line in css.splitlines() if 'font-family:"Inter"' in line)
    assert "font-display:optional" in inter
    url = "/fonts/inter-latin-wght-normal.woff2"
    assert url.rsplit("/", 1)[1] in inter
    demo = ROOT / "examples/demo"
    for page in ("index.html", "proofcard.py", *(f.name for f in demo.glob("proofcard_*.html"))):
        assert f'rel="preload" as="font" type="font/woff2" href="{url}"' in (demo / page).read_text(), page


def test_focused_control_scrolls_clear_of_the_consent_banner():
    js = (ROOT / "landing/public/consent.js").read_text()
    assert js.count("scrollPaddingBottom") == 2


def test_header_matches_the_landing_and_replay_is_announced():
    page = (ROOT / "examples/demo/index.html").read_text()
    assert '<header class="site-head">' in page and 'class="site-wrap hbar"' in page
    assert ".bar{position:relative" not in page  # .bar belongs to the score rows
    assert 'id="announce" role="status"' in page
    assert "getElementById('announce').textContent = 'Result shown below.'" in page


def test_failed_recorded_check_prints_a_line():
    page = (Path(__file__).resolve().parents[1] / "examples/demo/index.html").read_text()
    assert "Recorded result: check failed" in page
    assert "allHeld ? 'inline-block' : 'none'" not in page
