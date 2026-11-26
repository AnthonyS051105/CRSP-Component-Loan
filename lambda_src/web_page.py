import base64
import hashlib
import re
from pathlib import Path


def page_response():
    html = Path(__file__).with_name("web_app.html").read_text(encoding="utf-8")

    def inline_hash(tag):
        code = re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1]
        digest = hashlib.sha256(code.encode("utf-8")).digest()
        return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"

    csp = " ".join([
        "default-src 'none';",
        f"style-src {inline_hash('style')};",
        f"script-src {inline_hash('script')};",
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ])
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
