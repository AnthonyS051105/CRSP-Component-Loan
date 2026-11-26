"""Preview atau kirim pengingat untuk pinjaman yang mendekati tenggat."""

import logging
import os
from datetime import UTC, datetime, timedelta, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from loan_api import get_store, utc_text


log = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))


def eligible(loan, lower, upper):
    return (
        "waktuKembali" not in loan
        and "pengingatTerkirimPada" not in loan
        and "pengingatDiklaimPada" not in loan
        and lower < loan["batasKembali"] <= upper
    )


def send(client, sender, loan):
    due = datetime.fromisoformat(loan["batasKembali"]).astimezone(WIB).strftime("%d-%m-%Y %H:%M WIB")
    client.send_email(
        FromEmailAddress=sender,
        Destination={"ToAddresses": [loan["emailPeminjam"]]},
        Content={"Simple": {
            "Subject": {"Data": "Pengingat pengembalian komponen laboratorium", "Charset": "UTF-8"},
            "Body": {"Text": {
                "Data": (
                    f"Halo {loan['namaPeminjam']},\n\n"
                    f"Mohon kembalikan komponen {loan['kodeKomponen']} sebelum {due}.\n"
                    "Jika sudah dikembalikan, abaikan pesan ini.\n"
                ),
                "Charset": "UTF-8",
            }},
        }},
    )


def handler(_event, _context):
    now = datetime.now(UTC)
    lower, upper = utc_text(now), utc_text(now + timedelta(hours=24))
    store = get_store()
    candidates = [loan for loan in store.list() if eligible(loan, lower, upper)]
    result = {"mode": "preview", "kandidat": len(candidates), "awalUtc": lower, "akhirUtc": upper}
    if os.environ.get("REMINDER_MODE") != "SEND":
        return result

    sender = os.environ["SES_FROM_EMAIL"]
    client = boto3.client(
        "sesv2", region_name=os.environ.get("SES_REGION") or None,
        config=Config(retries={"total_max_attempts": 1}, connect_timeout=5, read_timeout=12),
    )
    result.update(mode="send", terkirim=0, perluDiperiksa=0)
    for loan in candidates:
        if _context is not None and _context.get_remaining_time_in_millis() < 20_000:
            log.warning("Waktu Lambda hampir habis. Kandidat sisanya akan diperiksa pada jadwal berikutnya.")
            break
        claim = utc_text(datetime.now(UTC))
        if not store.claim_reminder(loan, claim):
            continue
        try:
            current = store.get(loan["id"])
        except Exception:
            store.finish_reminder(loan, claim)
            raise
        if "waktuKembali" in current or current["batasKembali"] <= claim:
            store.finish_reminder(loan, claim)
            continue
        try:
            send(client, sender, current)
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if 400 <= status < 500 and status not in {408, 499}:
                store.finish_reminder(loan, claim)
                log.warning("SES menolak permintaan untuk %s, HTTP %s.", loan["id"], status)
            else:
                log.error("Hasil pengiriman untuk %s belum diketahui. Klaim dipertahankan.", loan["id"])
            result["perluDiperiksa"] += 1
        except Exception:
            log.error("Hasil pengiriman untuk %s belum diketahui. Klaim dipertahankan.", loan["id"])
            result["perluDiperiksa"] += 1
        else:
            store.finish_reminder(loan, claim, utc_text(datetime.now(UTC)))
            result["terkirim"] += 1
    return result
