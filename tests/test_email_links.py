"""Cloudflare rewrites every email address into `/cdn-cgi/l/email-protection`, a 404 for crawlers
and a dead link without JavaScript. The `email_off` comments switch that off per page body."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("page", ["landing/src/layouts/Layout.astro", "examples/demo/index.html"])
def test_page_body_is_excluded_from_email_obfuscation(page):
    body = (ROOT / page).read_text(encoding="utf-8").split("<body", 1)[1].split("</body>", 1)[0]
    assert body.split(">", 1)[1].lstrip().startswith("<!--email_off-->")
    assert body.rstrip().endswith("<!--/email_off-->")
