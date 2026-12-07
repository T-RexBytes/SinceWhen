import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'"
)


def test_site_security_headers_and_mirror_csp_match_the_trd() -> None:
    headers = (SITE / "public" / "_headers").read_text("utf-8")
    assert headers.split("\n\n")[0].splitlines() == [
        "/*",
        f"  Content-Security-Policy: {CSP}",
        "  Strict-Transport-Security: max-age=31536000",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: no-referrer",
        "  Permissions-Policy: interest-cohort=()",
    ]
    for path in ("/data/index.json", "/data/status.json"):
        assert f"{path}\n  Cache-Control: max-age=30\n" in headers
    assert "/data/editions/*\n  Cache-Control: max-age=300\n" in headers  # takedowns
    for path in ("/assets/*", "/fonts/*"):
        assert f"{path}\n  Cache-Control: public, max-age=604800, immutable\n" in headers

    html = (SITE / "index.html").read_text("utf-8")
    policies = re.findall(r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"', html)
    assert policies == [CSP.replace("frame-ancestors 'none'; ", "")]
    assert html.index("Content-Security-Policy") < html.index('src="./theme.js"')
