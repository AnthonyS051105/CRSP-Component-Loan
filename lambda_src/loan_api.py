import base64
import hmac
import json
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

import boto3

from loan_store import Conflict, LoanStore, NotFound
from web_page import page_response


FIELDS = {"kodeKomponen", "namaPeminjam", "emailPeminjam", "batasKembali"}
STATUSES = {"Aktif", "Terlambat", "Dikembalikan"}
CODE = re.compile(r"[A-Za-z0-9-]{1,40}")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")
NIM = re.compile(r"[A-Za-z0-9/.\-]{5,30}")
REQUEST_FIELDS = {"kodeKomponen", "namaPemohon", "nim", "emailPemohon", "keperluan", "durasiHari"}
log = logging.getLogger(__name__)


class InvalidInput(Exception):
    pass


@lru_cache
def get_store():
    client = boto3.client("dynamodb", endpoint_url=os.environ.get("DDB_ENDPOINT_URL"))
    return LoanStore(client, os.environ["TABLE_NAME"])


@lru_cache
def load_catalog():
    content = json.loads(Path(__file__).with_name("katalog_crsp.json").read_text(encoding="utf-8"))
    fields = ("kodeKomponen", "nama", "kategori", "asalProyek", "tahunCapstone", "kondisi")
    items = [{field: item[field] for field in fields} for item in content["komponen"]]
    return bool(content["dataContoh"]), {item["kodeKomponen"]: item for item in items}


def catalog_response(store):
    is_demo, items = load_catalog()
    catalog = [
        {**item, "tersedia": not store.has_active_loan(code)}
        for code, item in items.items()
    ]
    return response(200, {"dataContoh": is_demo, "komponen": catalog})


def utc_text(timestamp):
    return timestamp.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def code_value(value):
    if not isinstance(value, str) or not CODE.fullmatch(value.strip()):
        raise InvalidInput("Gunakan 1 sampai 40 karakter huruf, angka, atau tanda hubung untuk kode.")
    return value.strip().upper()


def clean_values(data, now):
    values = {}
    if "kodeKomponen" in data:
        values["kodeKomponen"] = code_value(data["kodeKomponen"])
    if "namaPeminjam" in data:
        name = data["namaPeminjam"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise InvalidInput("Nama peminjam harus berisi 1 sampai 100 karakter.")
        values["namaPeminjam"] = name.strip()
    if "emailPeminjam" in data:
        email = data["emailPeminjam"]
        if not isinstance(email, str) or len(email.strip()) > 254 or not EMAIL.fullmatch(email.strip()):
            raise InvalidInput("Format email peminjam tidak valid.")
        values["emailPeminjam"] = email.strip()
    if "batasKembali" in data:
        date = data["batasKembali"]
        if not isinstance(date, str) or not DATE.fullmatch(date):
            raise InvalidInput("Isi tenggat dengan waktu ISO 8601 dan zona waktu.")
        try:
            date = datetime.fromisoformat(date)
            converted = utc_text(date)
        except (ValueError, OverflowError) as error:
            raise InvalidInput("Tenggat tidak valid.") from error
        if date <= now:
            raise InvalidInput("Batas pengembalian harus berada di masa depan.")
        values["batasKembali"] = converted
    return values


def read_body(event):
    raw = event.get("body")
    if not isinstance(raw, str):
        raise InvalidInput("Kirim request body dalam bentuk objek JSON.")
    try:
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        data = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise InvalidInput("Request body bukan JSON yang valid.") from error
    if not isinstance(data, dict):
        raise InvalidInput("Request body harus berupa objek JSON.")
    return data


def public_loan(item, now):
    data = {
        key: item.get(key)
        for key in (
            "id", "kodeKomponen", "namaPeminjam", "emailPeminjam", "waktuPinjam",
            "batasKembali", "waktuKembali", "pengingatTerkirimPada",
        )
    }
    if item.get("nim"):
        data["nim"] = item["nim"]
    if data["waktuKembali"] is not None:
        data["status"] = "Dikembalikan"
    elif data["batasKembali"] <= now:
        data["status"] = "Terlambat"
    else:
        data["status"] = "Aktif"

    if data["pengingatTerkirimPada"]:
        data["statusPengingat"] = "Terkirim"
    elif "pengingatDiklaimPada" in item:
        data["statusPengingat"] = "Dalam proses"
    elif data["status"] == "Aktif" and data["batasKembali"] <= utc_text(
        datetime.fromisoformat(now) + timedelta(hours=24)
    ):
        data["statusPengingat"] = "Segera jatuh tempo"
    elif data["status"] == "Aktif":
        data["statusPengingat"] = "Belum waktunya"
    else:
        data["statusPengingat"] = "Tidak dijadwalkan"
    return data


def text_field(data, key, low, high, message):
    value = data[key]
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise InvalidInput(message)
    return value.strip()


def clean_request(data):
    if set(data) != REQUEST_FIELDS:
        raise InvalidInput("Isi kode unit, nama, NIM, email, keperluan, dan lama pinjam.")
    code = code_value(data["kodeKomponen"])
    if code not in load_catalog()[1]:
        raise InvalidInput("Kode komponen tidak terdaftar dalam katalog CRSP.")
    nim = text_field(data, "nim", 5, 30, "NIM harus berisi 5 sampai 30 karakter.")
    if not NIM.fullmatch(nim):
        raise InvalidInput("NIM hanya boleh berisi huruf, angka, garis miring, titik, atau tanda hubung.")
    email = clean_values({"emailPeminjam": data["emailPemohon"]}, None)["emailPeminjam"]
    days = data["durasiHari"]
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 14:
        raise InvalidInput("Lama pinjam harus 1 sampai 14 hari.")
    return {
        "kodeKomponen": code,
        "namaPemohon": text_field(data, "namaPemohon", 1, 100, "Nama harus berisi 1 sampai 100 karakter."),
        "nim": nim,
        "emailPemohon": email,
        "keperluan": text_field(data, "keperluan", 10, 300, "Jelaskan keperluan dalam 10 sampai 300 karakter."),
        "durasiHari": days,
    }


def public_request(item, loan=None, staff=False, now=None):
    data = {key: item.get(key) for key in (
        "id", "kodeKomponen", "namaPemohon", "status", "durasiHari", "waktuPengajuan",
        "waktuDiproses", "catatanPengurus", "idPeminjaman",
    )}
    data["durasiHari"] = int(data["durasiHari"])
    data["namaKomponen"] = load_catalog()[1][item["kodeKomponen"]]["nama"]
    if staff:
        data.update({key: item.get(key) for key in ("nim", "emailPemohon", "keperluan")})
    if loan is not None:
        shown = public_loan(loan, now)
        data["batasKembali"] = shown["batasKembali"]
        data["waktuKembali"] = shown["waktuKembali"]
        data["statusPeminjaman"] = shown["status"]
    return data


def request_loan(store, item, now):
    if not item.get("idPeminjaman"):
        return None
    try:
        return store.get(item["idPeminjaman"])
    except NotFound:
        return None


def uuid_param(event):
    try:
        return str(UUID((event.get("pathParameters") or {}).get("id", "")))
    except ValueError as error:
        raise InvalidInput("ID harus berupa UUID.") from error


def public_request_route(event, store):
    key = event.get("routeKey")
    now = utc_text(datetime.now(UTC))
    if key == "POST /pengajuan":
        values = clean_request(read_body(event))
        if store.has_active_loan(values["kodeKomponen"]):
            raise Conflict("Unit ini sedang dipinjam. Pilih unit lain atau coba lagi nanti.")
        request_id = str(uuid4())
        item = {"pk": f"AJUKAN#{request_id}", "id": request_id, "status": "Menunggu",
                "waktuPengajuan": now, "versi": 1, **values}
        store.create_request(item)
        return response(201, public_request(item))
    item = store.get_request(uuid_param(event))
    return response(200, public_request(item, request_loan(store, item, now), now=now))


def staff_request_route(event, store, now, timestamp):
    key = event.get("routeKey")
    if key == "GET /pengajuan":
        status = (event.get("queryStringParameters") or {}).get("status")
        if status is not None and status not in {"Menunggu", "Disetujui", "Ditolak"}:
            raise InvalidInput("Status harus Menunggu, Disetujui, atau Ditolak.")
        rows = [public_request(item, request_loan(store, item, timestamp), True, timestamp)
                for item in store.list_requests() if status is None or item["status"] == status]
        return response(200, sorted(rows, key=lambda row: row["waktuPengajuan"], reverse=True))
    item = store.get_request(uuid_param(event))
    if key == "DELETE /pengajuan/{id}":
        store.delete_request(item)
        return response(204)
    data = read_body(event)
    note = None
    if "catatan" in data:
        note = text_field(data, "catatan", 1, 200, "Catatan harus berisi 1 sampai 200 karakter.")
    if item["status"] != "Menunggu":
        raise Conflict("Pengajuan sudah diproses.")
    if data.get("setujui") is True and set(data) <= {"setujui", "batasKembali", "catatan"}:
        if "batasKembali" in data:
            due = clean_values({"batasKembali": data["batasKembali"]}, now)["batasKembali"]
        else:
            due = utc_text(now + timedelta(days=int(item["durasiHari"])))
        loan_id = str(uuid4())
        loan = {"pk": f"PINJAM#{loan_id}", "id": loan_id, "kodeKomponen": item["kodeKomponen"],
                "namaPeminjam": item["namaPemohon"], "emailPeminjam": item["emailPemohon"],
                "nim": item["nim"], "idPengajuan": item["id"], "waktuPinjam": timestamp,
                "batasKembali": due, "versi": 1}
        changes = {"status": "Disetujui", "idPeminjaman": loan_id, "waktuDiproses": timestamp}
        if note:
            changes["catatanPengurus"] = note
        store.approve_request(item, loan, changes)
        item = {**item, **changes, "versi": item["versi"] + 1}
        return response(200, public_request(item, loan, True, timestamp))
    if data.get("tolak") is True and note and set(data) == {"tolak", "catatan"}:
        changes = {"status": "Ditolak", "catatanPengurus": note, "waktuDiproses": timestamp}
        store.reject_request(item, changes)
        return response(200, public_request({**item, **changes}, None, True, timestamp))
    raise InvalidInput("Kirim setujui bernilai true, atau tolak bernilai true beserta catatan.")


def response(status, payload=None):
    headers = {"cache-control": "no-store"}
    if payload is None:
        return {"statusCode": status, "headers": headers, "body": ""}
    headers["content-type"] = "application/json; charset=utf-8"
    return {"statusCode": status, "headers": headers, "body": json.dumps(payload, ensure_ascii=False)}


def route(event, store):
    key = event.get("routeKey")
    now = datetime.now(UTC)
    timestamp = utc_text(now)
    if key == "POST /peminjaman":
        data = read_body(event)
        if set(data) != FIELDS:
            raise InvalidInput("Isi kodeKomponen, namaPeminjam, emailPeminjam, dan batasKembali.")
        values = clean_values(data, now)
        if values["kodeKomponen"] not in load_catalog()[1]:
            raise InvalidInput("Kode komponen tidak terdaftar dalam katalog CRSP.")
        loan_id = str(uuid4())
        item = {
            "pk": f"PINJAM#{loan_id}",
            "id": loan_id,
            "waktuPinjam": timestamp,
            "versi": 1,
            **values,
        }
        store.create(item)
        return response(201, public_loan(item, timestamp))

    if key == "GET /peminjaman":
        query = event.get("queryStringParameters") or {}
        kode = code_value(query["kodeKomponen"]) if "kodeKomponen" in query else None
        status = query.get("status")
        if status is not None and status not in STATUSES:
            raise InvalidInput("Status harus Aktif, Terlambat, atau Dikembalikan.")
        items = [public_loan(item, timestamp) for item in store.list(kode)]
        result = [item for item in items if status is None or item["status"] == status]
        return response(200, sorted(result, key=lambda item: item["waktuPinjam"], reverse=True))

    if key in {"GET /pengajuan", "PATCH /pengajuan/{id}", "DELETE /pengajuan/{id}"}:
        return staff_request_route(event, store, now, timestamp)

    if key not in {"PATCH /peminjaman/{id}", "DELETE /peminjaman/{id}"}:
        return response(404, {"pesan": "Route tidak ditemukan."})
    try:
        loan_id = str(UUID((event.get("pathParameters") or {}).get("id", "")))
    except ValueError as error:
        raise InvalidInput("ID peminjaman harus berupa UUID.") from error
    loan = store.get(loan_id)

    if key.startswith("DELETE"):
        if "waktuKembali" not in loan:
            raise Conflict("Catat pengembalian sebelum menghapus transaksi.")
        store.delete(loan)
        return response(204)

    data = read_body(event)
    if data == {"kembalikan": True} and data["kembalikan"] is True:
        if "waktuKembali" not in loan:
            loan = store.return_item(loan, timestamp)
    else:
        if not data or set(data) - (FIELDS - {"kodeKomponen"}):
            raise InvalidInput(
                "Ubah nama, email, atau tenggat. Untuk pengembalian, kirim hanya kembalikan bernilai true."
            )
        if "waktuKembali" in loan:
            raise Conflict("Transaksi yang sudah selesai tidak dapat diubah.")
        loan = store.revise(loan, clean_values(data, now))
    return response(200, public_loan(loan, timestamp))


def normalize_function_url(event):
    if event.get("routeKey") != "$default" or event.get("version") != "2.0":
        return event
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", "")
    path = event.get("rawPath") or http.get("path", "")
    match = re.fullmatch(r"/(peminjaman|pengajuan)/([^/]+)", path)
    if match and (method in {"PATCH", "DELETE"} or (match[1] == "pengajuan" and method == "GET")):
        return {**event, "routeKey": f"{method} /{match[1]}/{{id}}", "pathParameters": {"id": match[2]}}
    return {**event, "routeKey": f"{method} {path}"}


def handler(event, _context):
    try:
        event = normalize_function_url(event)
        if event.get("routeKey") == "GET /":
            return page_response()
        if event.get("routeKey") == "GET /katalog":
            return catalog_response(get_store())
        if event.get("routeKey") in {"POST /pengajuan", "GET /pengajuan/{id}"}:
            return public_request_route(event, get_store())
        configured = os.environ.get("WEB_ACCESS_TOKEN", "")
        if len(configured) < 32 or not configured.isascii():
            return response(503, {"pesan": "Akses petugas belum dikonfigurasi."})
        headers = {key.lower(): value for key, value in (event.get("headers") or {}).items()}
        provided = headers.get("authorization", "")
        expected = ("Bearer " + configured).encode("utf-8")
        if not hmac.compare_digest(provided.encode("utf-8"), expected):
            return response(401, {"pesan": "Kode akses petugas tidak sesuai."})
        return route(event, get_store())
    except InvalidInput as error:
        return response(422, {"pesan": str(error)})
    except Conflict as error:
        return response(409, {"pesan": str(error)})
    except NotFound as error:
        return response(404, {"pesan": str(error)})
    except Exception:
        log.exception("Operasi peminjaman gagal.")
        return response(500, {"pesan": "Terjadi kesalahan di server."})


if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") and os.environ.get("TABLE_NAME"):
    # Fase init Lambda: klien boto3, katalog, dan halaman disiapkan sebelum request
    # pertama, sehingga environment baru tidak membuat pengguna menunggu.
    from web_page import build_page

    get_store()
    load_catalog()
    build_page()

