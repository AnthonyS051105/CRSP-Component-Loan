import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path

FONTS = (
    ("IBM Plex Sans", 400, "sans-400.woff2"),
    ("IBM Plex Sans", 500, "sans-500.woff2"),
    ("IBM Plex Sans", 600, "sans-600.woff2"),
    ("IBM Plex Mono", 500, "mono-500.woff2"),
)


def font_css():
    base = Path(__file__).with_name("fonts")
    rules = []
    for family, weight, filename in FONTS:
        data = base64.b64encode((base / filename).read_bytes()).decode("ascii")
        rules.append(
            f'@font-face{{font-family:"{family}";font-weight:{weight};font-style:normal;'
            f"font-display:swap;src:url(data:font/woff2;base64,{data}) format(\"woff2\")}}"
        )
    return "".join(rules)


@lru_cache
def build_page():
    html = Path(__file__).with_name("web_app.html").read_text(encoding="utf-8")
    html = html.replace("/*__FONTS__*/", font_css())

    def inline_hash(tag):
        code = re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1]
        digest = hashlib.sha256(code.encode("utf-8")).digest()
        return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"

    csp = " ".join([
        "default-src 'none';",
        f"style-src {inline_hash('style')};",
        f"script-src {inline_hash('script')};",
        "font-src data:;",
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ])
    return html, csp


def page_response():
    html, csp = build_page()
    return {
        "statusCode": 200,
        "headers": {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store",
            "content-security-policy": csp,
            "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer",
        },
        "body": html,
    }
