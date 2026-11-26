import base64
import json
import os
import sys
import unittest
from unittest.mock import patch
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
            WEB_ACCESS_TOKEN="token-demo-test-" + uuid4().hex,
            REMINDER_MODE="PREVIEW",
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
        event = {
            "version": "2.0", "routeKey": f"{method} {parsed.path}",
            "headers": {"authorization": "Bearer " + os.environ["WEB_ACCESS_TOKEN"]},
        }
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

    def payload(self, kode="CRSP-ESP32-01", hours=6):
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
        status, near = self.request("POST", "/peminjaman", self.payload("CRSP-ESP32-01"), encode_body=True)
        self.assertEqual(status, 201)
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-DHT22-01", hours=35))
        self.assertEqual(preview({}, None)["kandidat"], 1)
        self.check("PATCH", f"/peminjaman/{near['id']}", 200, {"kembalikan": True})
        self.assertEqual(preview({}, None)["kandidat"], 0)

    def test_website_and_authentication(self):
        page = handler({"routeKey": "GET /"}, None)
        self.assertEqual(page["statusCode"], 200)
        self.assertIn("Peminjaman Komponen CRSP", page["body"])
        self.assertIn("sha256-", page["headers"]["content-security-policy"])
        for token in ("", "Bearer salah"):
            denied = handler({"routeKey": "GET /peminjaman", "headers": {"authorization": token}}, None)
            self.assertEqual(denied["statusCode"], 401)

    def test_catalog_is_public_tracks_availability_and_hides_borrower(self):
        def item():
            result = handler({"routeKey": "GET /katalog"}, None)
            self.assertEqual(result["statusCode"], 200)
            content = json.loads(result["body"])
            self.assertTrue(content["dataContoh"])
            self.assertNotIn("emailPeminjam", result["body"])
            self.assertNotIn("idPeminjaman", result["body"])
            return next(row for row in content["komponen"] if row["kodeKomponen"] == "CRSP-ESP32-01")

        self.assertTrue(item()["tersedia"])
        self.check("POST", "/peminjaman", 422, self.payload("TIDAK-TERDAFTAR"))
        created = self.check("POST", "/peminjaman", 201, self.payload("crsp-esp32-01"))
        self.assertFalse(item()["tersedia"])
        self.check("PATCH", f"/peminjaman/{created['id']}", 200, {"kembalikan": True})
        self.assertTrue(item()["tersedia"])

    def test_dashboard_reminder_without_ses_or_scheduler(self):
        near = self.check("POST", "/peminjaman", 201, self.payload("CRSP-ESP32-01", hours=6))
        far = self.check("POST", "/peminjaman", 201, self.payload("CRSP-DHT22-01", hours=35))
        self.assertEqual(near["statusPengingat"], "Segera jatuh tempo")
        self.assertEqual(far["statusPengingat"], "Belum waktunya")
        near = self.check("PATCH", f"/peminjaman/{near['id']}", 200, {"kembalikan": True})
        self.assertEqual(near["statusPengingat"], "Tidak dijadwalkan")

    def test_function_url_supports_page_and_protected_crud(self):
        def invoke(method, path, data=None, authorize=True):
            event = {
                "version": "2.0", "routeKey": "$default", "rawPath": path,
                "requestContext": {"http": {"method": method, "path": path}},
            }
            if authorize:
                event["headers"] = {"authorization": "Bearer " + os.environ["WEB_ACCESS_TOKEN"]}
            if data is not None:
                event["body"] = json.dumps(data)
            return handler(event, None)

        self.assertEqual(invoke("GET", "/", authorize=False)["statusCode"], 200)
        self.assertEqual(invoke("GET", "/katalog", authorize=False)["statusCode"], 200)
        self.assertEqual(invoke("GET", "/peminjaman", authorize=False)["statusCode"], 401)
        created = invoke("POST", "/peminjaman", self.payload())
        self.assertEqual(created["statusCode"], 201)
        loan_id = json.loads(created["body"])["id"]
        result = invoke("PATCH", f"/peminjaman/{loan_id}", {"kembalikan": True})
        self.assertEqual(result["statusCode"], 200)
        self.assertEqual(invoke("DELETE", f"/peminjaman/{loan_id}")["statusCode"], 204)

    def test_send_reminder_and_publish_status(self):
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-ESP32-01"))
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-DHT22-01", hours=35))
        with patch.dict(os.environ, {"REMINDER_MODE": "SEND", "SES_FROM_EMAIL": "lab@example.com"}):
            with patch("reminder_preview.boto3.client") as mock_client:
                self.assertEqual(preview({}, None)["terkirim"], 1)
                self.assertEqual(preview({}, None)["terkirim"], 0)
                mock_client.return_value.send_email.assert_called_once()
        data = self.check("GET", "/peminjaman?kodeKomponen=CRSP-ESP32-01", 200)[0]
        self.assertEqual(data["statusPengingat"], "Terkirim")
        self.assertTrue(data["pengingatTerkirimPada"])

    def test_uncertain_send_is_not_repeated(self):
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-LCD-01"))
        with patch.dict(os.environ, {"REMINDER_MODE": "SEND", "SES_FROM_EMAIL": "lab@example.com"}):
            with patch("reminder_preview.boto3.client") as mock_client:
                mock_client.return_value.send_email.side_effect = TimeoutError()
                self.assertEqual(preview({}, None)["perluDiperiksa"], 1)
                self.assertEqual(preview({}, None)["terkirim"], 0)
                mock_client.return_value.send_email.assert_called_once()
        data = self.check("GET", "/peminjaman?kodeKomponen=CRSP-LCD-01", 200)[0]
        self.assertEqual(data["statusPengingat"], "Dalam proses")

    def sns_env(self):
        return patch.dict(os.environ, {
            "REMINDER_MODE": "SNS",
            "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:crsp-pengingat-track-c",
        })

    def test_sns_digest_sent_once_and_marks_sent(self):
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-ESP32-01"))
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-UNO-01", hours=3))
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-DHT22-01", hours=35))
        with self.sns_env(), patch("reminder_preview.boto3.client") as mock_client:
            self.assertEqual(preview({}, None)["terkirim"], 2)
            self.assertEqual(preview({}, None)["terkirim"], 0)
            publish = mock_client.return_value.publish
            publish.assert_called_once()
            message = publish.call_args.kwargs["Message"]
        self.assertIn("2 peminjaman", message)
        self.assertLess(message.index("CRSP-UNO-01"), message.index("CRSP-ESP32-01"))
        self.assertNotIn("CRSP-DHT22-01", message)
        for kode in ("CRSP-ESP32-01", "CRSP-UNO-01"):
            data = self.check("GET", f"/peminjaman?kodeKomponen={kode}", 200)[0]
            self.assertEqual(data["statusPengingat"], "Terkirim")

    def test_sns_uncertain_publish_keeps_claim(self):
        self.check("POST", "/peminjaman", 201, self.payload("CRSP-LCD-01"))
        with self.sns_env(), patch("reminder_preview.boto3.client") as mock_client:
            mock_client.return_value.publish.side_effect = TimeoutError()
            self.assertEqual(preview({}, None)["perluDiperiksa"], 1)
            self.assertEqual(preview({}, None)["terkirim"], 0)
            mock_client.return_value.publish.assert_called_once()
        data = self.check("GET", "/peminjaman?kodeKomponen=CRSP-LCD-01", 200)[0]
        self.assertEqual(data["statusPengingat"], "Dalam proses")

    def test_sns_rejected_publish_releases_claim(self):
        from botocore.exceptions import ClientError

        self.check("POST", "/peminjaman", 201, self.payload("CRSP-BRD-01"))
        denied = ClientError(
            {"Error": {"Code": "AuthorizationError"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, "Publish"
        )
        with self.sns_env(), patch("reminder_preview.boto3.client") as mock_client:
            mock_client.return_value.publish.side_effect = denied
            self.assertEqual(preview({}, None)["perluDiperiksa"], 1)
            self.assertEqual(preview({}, None)["perluDiperiksa"], 1)
            self.assertEqual(mock_client.return_value.publish.call_count, 2)
        data = self.check("GET", "/peminjaman?kodeKomponen=CRSP-BRD-01", 200)[0]
        self.assertEqual(data["statusPengingat"], "Segera jatuh tempo")

    @unittest.skipUnless(os.environ.get("DDB_ENDPOINT_URL"), "Konkuren diuji di DynamoDB Local")
    def test_parallel_create_allows_one_active_loan(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            attempts = list(pool.map(
                lambda _: self.request("POST", "/peminjaman", self.payload()), range(6)
            ))
        self.assertEqual(sorted(status for status, _ in attempts), [201] + [409] * 5)
        self.assertEqual(len(self.check("GET", "/peminjaman?status=Aktif", 200)), 1)
