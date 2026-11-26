import base64
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

import boto3
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "lambda_src"), str(ROOT / "scripts")]

from loan_api import get_store, handler
from reminder_preview import handler as preview
from uji_http import exercise


class TrackCTest(unittest.TestCase):
    def setUp(self):
        endpoint = os.environ.get("DDB_ENDPOINT_URL")
        os.environ.update(
            AWS_ACCESS_KEY_ID="local",
            AWS_SECRET_ACCESS_KEY="local",
            AWS_DEFAULT_REGION="us-east-1",
            TABLE_NAME="lab-loan-test-" + uuid4().hex,
        )
        if not endpoint:
            mock = mock_aws()
            mock.start()
            self.addCleanup(mock.stop)
        get_store.cache_clear()
        self.addCleanup(get_store.cache_clear)
        self.client = get_store().client
        self.client.create_table(
            TableName=os.environ["TABLE_NAME"],
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
        )
        if endpoint:
            self.addCleanup(self.client.delete_table, TableName=os.environ["TABLE_NAME"])

    def request(self, method, path, data=None, encode_body=False):
        parsed = urlsplit(path)
        event = {"version": "2.0", "routeKey": f"{method} {parsed.path}"}
        if parsed.query:
            event["queryStringParameters"] = dict(parse_qsl(parsed.query))
        if parsed.path.startswith("/peminjaman/"):
            event["routeKey"] = f"{method} /peminjaman/{{id}}"
            event["pathParameters"] = {"id": parsed.path.rsplit("/", 1)[1]}
        if data is not None:
            body = json.dumps(data).encode()
            event["body"] = base64.b64encode(body).decode() if encode_body else body.decode()
            event["isBase64Encoded"] = encode_body
        result = handler(event, None)
        return result["statusCode"], json.loads(result["body"]) if result["body"] else None

    def check(self, method, path, expected, data=None):
        status, result = self.request(method, path, data)
        self.assertEqual(status, expected, msg=result)
        return result

    def payload(self, kode="LAB-003", hours=6):
        return {
            "kodeKomponen": kode,
            "namaPeminjam": "Demo",
            "emailPeminjam": "demo@example.com",
            "batasKembali": (datetime.now(UTC) + timedelta(hours=hours)).isoformat(),
        }

    def test_crud_conflict_duplicate_return_and_cleanup(self):
        exercise(self.check)

    def test_bad_input(self):
        data = self.payload()
        for value in ("waktu salah", "2027-06-07T12:00:00", "9999-12-31T23:59:59-05:00"):
            self.check("POST", "/peminjaman", 422, {**data, "batasKembali": value})
        item = self.check("POST", "/peminjaman", 201, data)
        path = f"/peminjaman/{item['id']}"
        for change in ({"kembalikan": 1}, {"kodeKomponen": "BARU"}, {"namaPeminjam": None}, {}):
            self.check("PATCH", path, 422, change)
        self.check("GET", "/peminjaman?status=unknown", 422)

    def test_preview_and_return(self):
        status, near = self.request("POST", "/peminjaman", self.payload("DEKAT"), encode_body=True)
        self.assertEqual(status, 201)
        self.check("POST", "/peminjaman", 201, self.payload("JAUH", hours=35))
        self.assertEqual(preview({}, None)["kandidat"], 1)
        self.check("PATCH", f"/peminjaman/{near['id']}", 200, {"kembalikan": True})
        self.assertEqual(preview({}, None)["kandidat"], 0)

    @unittest.skipUnless(os.environ.get("DDB_ENDPOINT_URL"), "Konkuren diuji di DynamoDB Local")
    def test_parallel_create_allows_one_active_loan(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            attempts = list(pool.map(
                lambda _: self.request("POST", "/peminjaman", self.payload()), range(6)
            ))
        self.assertEqual(sorted(status for status, _ in attempts), [201] + [409] * 5)
        self.assertEqual(len(self.check("GET", "/peminjaman?status=Aktif", 200)), 1)
