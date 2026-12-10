"""Jalankan Logika Lambda dan website dari laptop dengan DynamoDB Local."""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lambda_src"))
os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("DDB_ENDPOINT_URL", "http://127.0.0.1:8000")
os.environ.setdefault("TABLE_NAME", "lab-loan-track-c-local")

from botocore.exceptions import ClientError
from loan_api import get_store, handler


class LocalHTTP(BaseHTTPRequestHandler):
    def handle_route(self):
        url = urlsplit(self.path)
        route = url.path
        headers = dict(self.headers.items())
        length = int(self.headers.get("Content-Length", 0))
        payload = self.rfile.read(length).decode("utf-8") if length else None
        params = {}
        for prefix in ("/peminjaman/", "/pengajuan/"):
            if route.startswith(prefix):
                params["id"] = route.split("/")[-1]
                route = prefix + "{id}"
        result = handler({
            "version": "2.0", "routeKey": f"{self.command} {route}",
            "headers": headers, "body": payload, "pathParameters": params,
            "queryStringParameters": dict(parse_qsl(url.query)),
        }, None)
        body = result["body"].encode("utf-8")
        self.send_response(result["statusCode"])
        for key, value in result["headers"].items():
            self.send_header(key, value)
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_route


if __name__ == "__main__":
    endpoint = urlsplit(os.environ["DDB_ENDPOINT_URL"])
    if endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}:
        sys.exit("Gunakan DynamoDB Local pada loopback.")
    token = os.environ.get("WEB_ACCESS_TOKEN", "")
    if len(token) < 32:
        sys.exit("Atur WEB_ACCESS_TOKEN dengan minimal 32 karakter.")
    config = json.loads((Path(__file__).resolve().parents[1] / "infra/dynamodb-table.json").read_text())
    config["TableName"] = os.environ["TABLE_NAME"]
    try:
        get_store().client.create_table(**config)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceInUseException":
            raise
    print("Website lokal tersedia di http://127.0.0.1:8080/", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", 8080), LocalHTTP) as server:
        server.serve_forever()
