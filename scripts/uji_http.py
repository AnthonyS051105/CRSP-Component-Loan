"""Uji empat route HTTP API dengan data demo dan kode akses petugas."""

import argparse
import getpass
import json
import os
import re
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen



def exercise(request, keep=False, code="CRSP-ESP32-01"):
    now = datetime.now(UTC)
    demo = {
        "kodeKomponen": code.strip().upper(),
        "namaPeminjam": "Peminjam Demo",
        "emailPeminjam": "demo@example.com",
        "batasKembali": (now + timedelta(hours=12)).isoformat(),
    }
    list_path = "/peminjaman?" + urlencode({"kodeKomponen": demo["kodeKomponen"].lower()})

    def require(valid, reason):
        if not valid:
            raise RuntimeError(reason)

    catalog = request("GET", "/katalog", 200)["komponen"]
    unit = next((item for item in catalog if item["kodeKomponen"] == demo["kodeKomponen"]), None)
    require(unit is not None and unit["tersedia"], "Pilih unit katalog yang tersedia melalui --kode.")
    baseline = request("GET", list_path, 200)
    baseline_ids = {item["id"] for item in baseline}
    request("POST", "/peminjaman", 422, {**demo, "batasKembali": (now - timedelta(days=1)).isoformat()})
    created = request("POST", "/peminjaman", 201, demo)
    first = f"/peminjaman/{created['id']}"
    require(created["status"] == "Aktif", "Status saat dibuat seharusnya Aktif.")
    request("POST", "/peminjaman", 409, {**demo, "kodeKomponen": demo["kodeKomponen"].lower()})
    request("DELETE", first, 409)
    read = request("GET", list_path, 200)
    require({item["id"] for item in read} == baseline_ids | {created["id"]}, "Daftar tidak berisi transaksi baru.")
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
        require({item["id"] for item in request("GET", list_path, 200)} == baseline_ids, "Data demo masih ditemukan.")
    exercise_requests(request, demo["kodeKomponen"], require)
    print("Semua pemeriksaan HTTP lulus.")


def exercise_requests(request, code, require):
    """Alur mahasiswa: ajukan tanpa kode akses, pengurus menyetujui, lalu bersihkan."""
    form = {
        "kodeKomponen": code, "namaPemohon": "Mahasiswa Demo", "nim": "00/000000/TK/00000",
        "emailPemohon": "mahasiswa@example.com", "keperluan": "Uji otomatis alur pengajuan CRSP",
        "durasiHari": 3,
    }
    for method, path in (("GET", "/peminjaman"), ("GET", "/pengajuan"), ("POST", "/peminjaman")):
        request(method, path, 401, {} if method == "POST" else None, auth=False)
    request("POST", "/pengajuan", 422, {**form, "nim": "1"}, auth=False)
    created = request("POST", "/pengajuan", 201, form, auth=False)
    path = f"/pengajuan/{created['id']}"
    require(created["status"] == "Menunggu", "Pengajuan baru seharusnya Menunggu.")
    request("POST", "/pengajuan", 409, form, auth=False)
    seen = request("GET", path, 200, auth=False)
    require("nim" not in seen and "emailPemohon" not in seen, "Status publik membocorkan NIM atau email.")
    request("PATCH", path, 401, {"setujui": True}, auth=False)
    request("DELETE", path, 409)
    approved = request("PATCH", path, 200, {"setujui": True, "catatan": "Ambil di sekretariat"})
    require(approved["statusPeminjaman"] == "Aktif", "Persetujuan belum membuat peminjaman aktif.")
    catalog = {item["kodeKomponen"]: item for item in request("GET", "/katalog", 200, auth=False)["komponen"]}
    require(not catalog[code]["tersedia"], "Katalog belum menandai unit dipinjam.")
    request("POST", "/pengajuan", 409, {**form, "nim": "00/000000/TK/00001"}, auth=False)
    loan = f"/peminjaman/{approved['idPeminjaman']}"
    request("PATCH", loan, 200, {"kembalikan": True})
    after = request("GET", path, 200, auth=False)
    require(after["statusPeminjaman"] == "Dikembalikan", "Status mahasiswa belum menampilkan pengembalian.")
    request("DELETE", loan, 204)
    request("DELETE", path, 204)
    request("GET", path, 404, auth=False)


def build_requester(base_url, region):
    parsed = urlsplit(base_url)
    expected = rf"[a-z0-9]+\.execute-api\.{re.escape(region)}\.amazonaws\.com"
    function_url = rf"[a-z0-9]+\.lambda-url\.{re.escape(region)}\.on\.aws"
    allowed_host = re.fullmatch(expected, parsed.netloc) or re.fullmatch(function_url, parsed.netloc)
    if (parsed.scheme != "https" or not allowed_host
            or parsed.query or parsed.fragment):
        raise ValueError("Gunakan Invoke URL API Gateway atau Lambda Function URL pada Region yang diberikan.")
    token = os.environ.get("WEB_ACCESS_TOKEN") or getpass.getpass("Kode akses petugas: ")
    if len(token) < 32:
        raise ValueError("Kode akses petugas harus diisi.")
    base = base_url.rstrip("/")

    def request(method, path, expected_status, payload=None, auth=True):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Authorization": "Bearer " + token} if auth else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            result = urlopen(Request(base + path, data=data, headers=headers, method=method), timeout=20)
        except HTTPError as error:
            result = error
        with result:
            status, raw = result.status, result.read().decode()
        print(f"{method} {path}{'' if auth else ' (tanpa kode akses)'} menghasilkan HTTP {status}")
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
    parser.add_argument("--kode", default="CRSP-ESP32-01", help="Kode unit katalog yang masih tersedia")
    parser.add_argument("--simpan-bukti", action="store_true", help="Simpan satu catatan demo selesai")
    args = parser.parse_args()
    try:
        exercise(build_requester(args.url, args.region), args.simpan_bukti, args.kode)
    except (RuntimeError, URLError, ValueError) as error:
        raise SystemExit(f"Uji belum lulus. {error}") from error
