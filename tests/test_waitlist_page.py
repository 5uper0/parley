"""The co-heir waitlist page collects mail, so its privacy conditions (C1, C3) are pinned here."""
import pathlib

LANDING = pathlib.Path(__file__).resolve().parent.parent / "landing"
PAGE = LANDING / "src" / "pages" / "es" / "lista-de-espera-herencia.astro"
TEXT = PAGE.read_text(encoding="utf-8")


def test_subject_is_fixed():
    assert 'encodeURIComponent("[lista de espera]")' in TEXT


def test_privacy_notice_with_controller_comes_before_the_button():
    notice = TEXT.index('id="privacidad"')
    assert notice < TEXT.index("Responsable: Oleh Veheria") < TEXT.index("href={MAILTO}")


def test_page_is_noindex_and_nothing_links_to_it():
    assert "\n  noindex\n" in TEXT
    linking = [
        str(p.relative_to(LANDING))
        for root in (LANDING / "src", LANDING / "public")
        for p in root.rglob("*")
        if p.is_file() and p != PAGE and PAGE.stem.encode() in p.read_bytes()
    ]
    assert not linking
