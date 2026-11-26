"""Uji empat route HTTP API dengan data demo dan request AWS SigV4."""

import argparse
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError


def exercise(request, keep=False):
    now = datetime.now(UTC)
    demo = {
        "kodeKomponen": f"ESP32-{uuid4().hex[:8].upper()}",
        "namaPeminjam": "Peminjam Demo",
        "emailPeminjam": "demo@example.com",
        "batasKembali": (now + timedelta(hours=12)).isoformat(),
    }
    list_path = "/peminjaman?" + urlencode({"kodeKomponen": demo["kodeKomponen"].lower()})

    def require(valid, reason):
        if not valid:
            raise RuntimeError(reason)

    empty = request("GET", list_path, 200)
    require(empty == [], "Data demo seharusnya belum ada.")
    request("POST", "/peminjaman", 422, {**demo, "batasKembali": (now - timedelta(days=1)).isoformat()})
    created = request("POST", "/peminjaman", 201, demo)
    first = f"/peminjaman/{created['id']}"
    require(created["status"] == "Aktif", "Status saat dibuat seharusnya Aktif.")
    request("POST", "/peminjaman", 409, {**demo, "kodeKomponen": demo["kodeKomponen"].lower()})
    request("DELETE", first, 409)
    read = request("GET", list_path, 200)
    require([item["id"] for item in read] == [created["id"]], "Daftar tidak berisi transaksi baru.")
    updated = request("PATCH", first, 200, {"namaPeminjam": "Peminjam Demo Revisi"})
    require(updated["namaPeminjam"] == "Peminjam Demo Revisi", "Nama peminjam belum berubah.")
    returned = request("PATCH", first, 200, {"kembalikan": True})
    require(returned["status"] == "Dikembalikan" and returned["waktuKembali"], "Pengembalian belum tercatat.")
    again = request("PATCH", first, 200, {"kembalikan": True})
    require(again["waktuKembali"] == returned["waktuKembali"], "Waktu pengembalian berubah.")

    second_loan = request("POST", "/peminjaman", 201, demo)
    second = f"/peminjaman/{second_loan['id']}"
    request("PATCH", second, 200, {"kembalikan": True})
    request("DELETE", second, 204)
    if keep:
        print(f"Catatan demo untuk screenshot DynamoDB: PINJAM#{created['id']}")
        print(f"Kode demo: {demo['kodeKomponen']}")
    else:
        request("DELETE", first, 204)
        request("DELETE", first, 404)
        require(request("GET", list_path, 200) == [], "Data demo masih ditemukan.")
    print("Semua pemeriksaan HTTP lulus.")


def signed_requester(base_url, region, profile):
    parsed = urlsplit(base_url)
    expected = rf"[a-z0-9]+\.execute-api\.{re.escape(region)}\.amazonaws\.com"
    if (parsed.scheme != "https" or not re.fullmatch(expected, parsed.netloc)
            or parsed.query or parsed.fragment):
        raise ValueError("Gunakan Invoke URL HTTPS API Gateway di Region yang diberikan.")
    session = boto3.Session(profile_name=profile, region_name=region)
    creds = session.get_credentials()
    if creds is None:
        raise ValueError("Kredensial AWS belum tersedia. Periksa sesi Learner Lab atau profil CLI.")
    base = base_url.rstrip("/")

    def request(method, path, expected_status, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        request = AWSRequest(method=method, url=base + path, data=data, headers=headers)
        SigV4Auth(creds.get_frozen_credentials(), "execute-api", region).add_auth(request)
        prepared = request.prepare()
        try:
            result = urlopen(Request(
                prepared.url, data=prepared.body, headers=dict(prepared.headers), method=method
            ), timeout=20)
        except HTTPError as error:
            result = error
        with result:
            status, raw = result.status, result.read().decode()
        print(f"{method} {path} menghasilkan HTTP {status}")
        if raw:
            print(raw)
        if status != expected_status:
            raise RuntimeError(f"Harapan HTTP {expected_status}, hasil HTTP {status}.")
        return json.loads(raw) if raw else None

    return request


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Invoke URL, termasuk stage bila digunakan")
    parser.add_argument("--region", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--simpan-bukti", action="store_true", help="Simpan satu catatan demo selesai")
    args = parser.parse_args()
    try:
        exercise(signed_requester(args.url, args.region, args.profile), args.simpan_bukti)
    except (BotoCoreError, RuntimeError, URLError, ValueError) as error:
        raise SystemExit(f"Uji belum lulus. {error}") from error
