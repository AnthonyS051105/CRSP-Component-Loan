"""Uji persistence dan failure/recovery pada deployment AWS yang sedang berjalan.

Skenario 1, persistence: catat satu peminjaman, paksa Lambda memakai execution
environment baru (setara restart) lewat perubahan konfigurasi, lalu pastikan
data tetap terbaca dari DynamoDB.

Skenario 2, failure/recovery: set reserved concurrency Lambda ke 0 sehingga
Function URL menolak request (HTTP 429), pulihkan batasnya, lalu pastikan
layanan kembali 200 dan data tidak hilang.

Butuh AWS CLI dengan sesi aktif dan WEB_ACCESS_TOKEN di environment atau
~/.config/crsp/web_access_token. Hasil dicetak sebagai log untuk bukti.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uji_http import build_requester  # noqa: E402

NORMAL_CONCURRENCY = 10


def stamp(message):
    print(f"[{datetime.now(UTC).strftime('%H:%M:%S')}] {message}", flush=True)


def aws(region, *args):
    result = subprocess.run(["aws", "--region", region, *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"aws {' '.join(args[:3])} gagal: {result.stderr.strip()}")
    return result.stdout


def status_of(base, token, path="/katalog"):
    request = Request(base + path, headers={"Authorization": "Bearer " + token})
    try:
        with urlopen(request, timeout=20) as response:
            return response.status
    except HTTPError as error:
        return error.code
    except URLError:
        return 0


def wait_status(base, token, expected, label, tries=20):
    for _ in range(tries):
        code = status_of(base, token)
        stamp(f"{label}: GET /katalog menghasilkan HTTP {code}")
        if code == expected:
            return
        time.sleep(3)
    raise RuntimeError(f"{label}: HTTP {expected} tidak tercapai.")


def restart_lambda(region, function):
    """Ubah satu variabel environment agar Lambda memakai execution environment baru."""
    config = json.loads(aws(region, "lambda", "get-function-configuration", "--function-name", function))
    variables = config.get("Environment", {}).get("Variables", {})
    variables["RESTART_MARK"] = datetime.now(UTC).isoformat()
    with tempfile.NamedTemporaryFile("w", suffix=".json") as handle:
        os.chmod(handle.name, 0o600)
        json.dump({"Variables": variables}, handle)
        handle.flush()
        aws(region, "lambda", "update-function-configuration", "--function-name", function,
            "--environment", f"file://{handle.name}")
    aws(region, "lambda", "wait", "function-updated", "--function-name", function)


def run(args):
    token = os.environ.get("WEB_ACCESS_TOKEN") or Path.home().joinpath(".config/crsp/web_access_token").read_text().strip()
    os.environ["WEB_ACCESS_TOKEN"] = token
    request = build_requester(args.url, args.region)
    base = args.url.rstrip("/")
    code = args.kode.upper()
    demo = {
        "kodeKomponen": code,
        "namaPeminjam": "Uji Ketahanan",
        "emailPeminjam": "ketahanan@example.com",
        "batasKembali": (datetime.now(UTC) + timedelta(hours=6)).isoformat(),
    }
    created = request("POST", "/peminjaman", 201, demo)
    item = f"/peminjaman/{created['id']}"
    stamp(f"Transaksi dibuat: PINJAM#{created['id']}")
    try:
        stamp("SKENARIO 1: persistence setelah restart Lambda")
        restart_lambda(args.region, args.fungsi)
        wait_status(base, token, 200, "setelah restart")
        rows = request("GET", "/peminjaman?" + "kodeKomponen=" + code, 200)
        if created["id"] not in {row["id"] for row in rows}:
            raise RuntimeError("Data hilang setelah restart.")
        stamp("LULUS: data tetap ada setelah Lambda restart.")

        stamp("SKENARIO 2: kegagalan layanan lalu pemulihan")
        aws(args.region, "lambda", "put-function-concurrency", "--function-name", args.fungsi,
            "--reserved-concurrent-executions", "0")
        stamp("Reserved concurrency diset 0, layanan sengaja dimatikan.")
        wait_status(base, token, 429, "saat gagal")
        stamp("Kegagalan terdeteksi: request ditolak HTTP 429.")
    finally:
        aws(args.region, "lambda", "put-function-concurrency", "--function-name", args.fungsi,
            "--reserved-concurrent-executions", str(NORMAL_CONCURRENCY))
        stamp(f"Reserved concurrency dikembalikan ke {NORMAL_CONCURRENCY}.")
    wait_status(base, token, 200, "setelah pemulihan")
    rows = request("GET", "/peminjaman?" + "kodeKomponen=" + code, 200)
    if created["id"] not in {row["id"] for row in rows}:
        raise RuntimeError("Data hilang setelah pemulihan.")
    stamp("LULUS: layanan pulih dan data tidak hilang.")
    request("PATCH", item, 200, {"kembalikan": True})
    request("DELETE", item, 204)
    stamp("Data uji dibersihkan. Semua skenario ketahanan lulus.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="Lambda Function URL")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--fungsi", default="lab-loan-api-track-c")
    parser.add_argument("--kode", default="CRSP-ESP32-01", help="Kode unit katalog yang masih tersedia")
    try:
        run(parser.parse_args())
    except (RuntimeError, URLError, ValueError, OSError) as error:
        raise SystemExit(f"Uji ketahanan belum lulus. {error}") from error
