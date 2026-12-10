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

    def request(self, method, path, data=None, encode_body=False, auth=True):
        parsed = urlsplit(path)
        event = {
            "version": "2.0", "routeKey": f"{method} {parsed.path}",
            "headers": {"authorization": "Bearer " + os.environ["WEB_ACCESS_TOKEN"]} if auth else {},
        }
        if parsed.query:
            event["queryStringParameters"] = dict(parse_qsl(parsed.query))
        for prefix in ("/peminjaman/", "/pengajuan/"):
            if parsed.path.startswith(prefix):
                event["routeKey"] = f"{method} {prefix}{{id}}"
                event["pathParameters"] = {"id": parsed.path.rsplit("/", 1)[1]}
        if data is not None:
            body = json.dumps(data).encode()
            event["body"] = base64.b64encode(body).decode() if encode_body else body.decode()
            event["isBase64Encoded"] = encode_body
        result = handler(event, None)
        return result["statusCode"], json.loads(result["body"]) if result["body"] else None

    def check(self, method, path, expected, data=None, auth=True):
        status, result = self.request(method, path, data, auth=auth)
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
        self.assertIn("Pinjam komponen", page["body"])
        self.assertIn("Ajukan peminjaman", page["body"])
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


class PengajuanTest(TrackCTest):
    def call(self, method, path, data=None, auth=False):
        parsed = urlsplit(path)
        route = parsed.path
        params = {}
        if route.count("/") == 2:
            route, params = route.rsplit("/", 1)[0] + "/{id}", {"id": route.rsplit("/", 1)[1]}
        event = {"version": "2.0", "routeKey": f"{method} {route}", "headers": {}, "pathParameters": params}
        if auth:
            event["headers"]["authorization"] = "Bearer " + os.environ["WEB_ACCESS_TOKEN"]
        if parsed.query:
            event["queryStringParameters"] = dict(parse_qsl(parsed.query))
        if data is not None:
            event["body"] = json.dumps(data)
        result = handler(event, None)
        return result["statusCode"], json.loads(result["body"]) if result["body"] else None

    def form(self, kode="CRSP-UNO-01", nim="22/123456/TK/12345"):
        return {"kodeKomponen": kode, "namaPemohon": "Sari Wulandari", "nim": nim,
                "emailPemohon": "sari@example.com", "keperluan": "Proyek akhir kendali penyiraman",
                "durasiHari": 7}

    def test_student_submits_without_access_code_and_staff_approves(self):
        status, created = self.call("POST", "/pengajuan", self.form())
        self.assertEqual(status, 201, created)
        self.assertEqual(created["status"], "Menunggu")
        self.assertNotIn("emailPemohon", created)
        self.assertNotIn("nim", created)
        self.assertEqual(self.call("POST", "/pengajuan", self.form())[0], 409)
        self.assertEqual(self.call("GET", "/pengajuan")[0], 401)
        self.assertEqual(self.call("PATCH", "/pengajuan/" + created["id"], {"setujui": True})[0], 401)

        status, queue = self.call("GET", "/pengajuan?status=Menunggu", auth=True)
        self.assertEqual((status, [row["id"] for row in queue]), (200, [created["id"]]))
        self.assertEqual(queue[0]["emailPemohon"], "sari@example.com")

        status, approved = self.call("PATCH", "/pengajuan/" + created["id"], {"setujui": True}, auth=True)
        self.assertEqual(status, 200, approved)
        self.assertEqual(approved["statusPeminjaman"], "Aktif")
        status, seen = self.call("GET", "/pengajuan/" + created["id"])
        self.assertEqual((status, seen["status"], seen["statusPeminjaman"]), (200, "Disetujui", "Aktif"))
        self.assertNotIn("emailPemohon", seen)
        catalog = {item["kodeKomponen"]: item for item in self.check("GET", "/katalog", 200)["komponen"]}
        self.assertFalse(catalog["CRSP-UNO-01"]["tersedia"])
        loans = self.check("GET", "/peminjaman?kodeKomponen=CRSP-UNO-01", 200)
        self.assertEqual(loans[0]["nim"], "22/123456/TK/12345")
        self.assertEqual(self.call("PATCH", "/pengajuan/" + created["id"], {"tolak": True, "catatan": "x"}, auth=True)[0], 409)
        self.assertEqual(self.call("POST", "/pengajuan", self.form(nim="22/999999/TK/00001"))[0], 409)

    def test_reject_frees_the_student_to_request_again_and_delete_rules(self):
        _, created = self.call("POST", "/pengajuan", self.form())
        path = "/pengajuan/" + created["id"]
        self.assertEqual(self.call("DELETE", path, auth=True)[0], 409)
        self.assertEqual(self.call("PATCH", path, {"tolak": True}, auth=True)[0], 422)
        status, rejected = self.call("PATCH", path, {"tolak": True, "catatan": "Unit sedang dikalibrasi"}, auth=True)
        self.assertEqual((status, rejected["status"]), (200, "Ditolak"))
        self.assertEqual(self.call("GET", path)[1]["catatanPengurus"], "Unit sedang dikalibrasi")
        self.assertEqual(self.call("POST", "/pengajuan", self.form())[0], 201)
        self.assertEqual(self.call("DELETE", path, auth=True)[0], 204)
        self.assertEqual(self.call("GET", path)[0], 404)

    def test_approval_fails_when_unit_was_taken_and_input_is_validated(self):
        _, first = self.call("POST", "/pengajuan", self.form())
        _, second = self.call("POST", "/pengajuan", self.form(nim="22/222222/TK/22222"))
        self.assertEqual(self.call("PATCH", "/pengajuan/" + first["id"], {"setujui": True}, auth=True)[0], 200)
        status, body = self.call("PATCH", "/pengajuan/" + second["id"], {"setujui": True}, auth=True)
        self.assertEqual(status, 409, body)
        self.assertEqual(self.call("GET", "/pengajuan/" + second["id"])[1]["status"], "Menunggu")
        for patch_ in ({"kodeKomponen": "NOPE-01"}, {"nim": "1"}, {"durasiHari": 30},
                       {"durasiHari": True}, {"keperluan": "pendek"}, {"emailPemohon": "bukan-email"}):
            self.assertEqual(self.call("POST", "/pengajuan", {**self.form("CRSP-LCD-01"), **patch_})[0], 422, patch_)
        self.assertEqual(self.call("POST", "/pengajuan", {**self.form("CRSP-LCD-01"), "ekstra": 1})[0], 422)
        self.assertEqual(self.call("GET", "/pengajuan/bukan-uuid")[0], 422)


class HalamanTest(unittest.TestCase):
    def test_page_embeds_fonts_and_csp_matches_inline_blocks(self):
        import base64
        import hashlib
        import re
        from web_page import build_page, page_response

        html, csp = build_page()
        self.assertNotIn("/*__FONTS__*/", html)
        self.assertEqual(html.count("data:font/woff2;base64,"), 4)
        self.assertIn("font-src data:", csp)
        for tag, directive in (("style", "style-src"), ("script", "script-src")):
            code = re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1]
            digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
            self.assertIn(f"{directive} 'sha256-{digest}'", csp)
        self.assertNotIn("style=", re.sub(r"<style>.*?</style>", "", html, flags=re.DOTALL).split("<script>")[0])
        self.assertEqual(page_response()["statusCode"], 200)
