"""Preview atau kirim pengingat untuk pinjaman yang mendekati tenggat.

REMINDER_MODE menentukan perilaku:
  PREVIEW (bawaan)  hitung kandidat tanpa mengirim apa pun
  SNS               kirim satu ringkasan ke topic SNS_TOPIC_ARN untuk pengurus
  SEND              kirim email per peminjam lewat SES dari SES_FROM_EMAIL
"""

import logging
import os
from datetime import UTC, datetime, timedelta, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from loan_api import get_store, utc_text


log = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))
CLIENT_CONFIG = Config(retries={"total_max_attempts": 1}, connect_timeout=5, read_timeout=12)


def due_text(loan):
    return datetime.fromisoformat(loan["batasKembali"]).astimezone(WIB).strftime("%d-%m-%Y %H:%M WIB")


def rejected(error):
    """True bila layanan pasti menolak permintaan, sehingga klaim aman dilepas."""
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    return 400 <= status < 500 and status not in {408, 499}


def eligible(loan, lower, upper):
    return (
        "waktuKembali" not in loan
        and "pengingatTerkirimPada" not in loan
        and "pengingatDiklaimPada" not in loan
        and lower < loan["batasKembali"] <= upper
    )


def send(client, sender, loan):
    due = due_text(loan)
    client.send_email(
        FromEmailAddress=sender,
        Destination={"ToAddresses": [loan["emailPeminjam"]]},
        Content={"Simple": {
            "Subject": {"Data": "Pengingat pengembalian komponen CRSP", "Charset": "UTF-8"},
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


def digest(loans):
    lines = [f"{len(loans)} peminjaman komponen CRSP jatuh tempo dalam 24 jam:", ""]
    for loan in sorted(loans, key=lambda item: item["batasKembali"]):
        lines.append(
            f"- {loan['kodeKomponen']}: {loan['namaPeminjam']} <{loan['emailPeminjam']}>, "
            f"batas {due_text(loan)}"
        )
    lines += ["", "Hubungi peminjam lalu catat pengembalian di dashboard pengurus CRSP."]
    return "\n".join(lines)


def notify_sns(store, candidates, result, context):
    """Kirim satu ringkasan ke pengurus. SNS hanya mengirim ke pelanggan topic yang sudah konfirmasi."""
    topic = os.environ["SNS_TOPIC_ARN"]
    client = boto3.client("sns", region_name=os.environ.get("SNS_REGION") or None, config=CLIENT_CONFIG)
    result.update(mode="sns", terkirim=0, perluDiperiksa=0)
    claimed = []
    try:
        for loan in candidates:
            if context is not None and context.get_remaining_time_in_millis() < 20_000:
                log.warning("Waktu Lambda hampir habis. Kandidat sisanya akan diperiksa pada jadwal berikutnya.")
                break
            claim = utc_text(datetime.now(UTC))
            if not store.claim_reminder(loan, claim):
                continue
            claimed.append((loan, claim))
            current = store.get(loan["id"])
            if "waktuKembali" in current or current["batasKembali"] <= claim:
                store.finish_reminder(*claimed.pop())
                continue
            claimed[-1] = (loan, claim, current)
    except Exception:
        for loan, claim, *_ in claimed:
            store.finish_reminder(loan, claim)
        raise
    if not claimed:
        return result

    try:
        client.publish(
            TopicArn=topic,
            Subject="Pengingat pengembalian komponen CRSP",
            Message=digest([current for _loan, _claim, current in claimed]),
        )
    except ClientError as error:
        if rejected(error):
            for loan, claim, _current in claimed:
                store.finish_reminder(loan, claim)
            log.warning("SNS menolak ringkasan pengingat: %s.", error.response["Error"].get("Code"))
        else:
            log.error("Hasil publish SNS belum diketahui. Klaim %s transaksi dipertahankan.", len(claimed))
        result["perluDiperiksa"] = len(claimed)
    except Exception:
        log.error("Hasil publish SNS belum diketahui. Klaim %s transaksi dipertahankan.", len(claimed))
        result["perluDiperiksa"] = len(claimed)
    else:
        sent = utc_text(datetime.now(UTC))
        for loan, claim, _current in claimed:
            store.finish_reminder(loan, claim, sent)
        result["terkirim"] = len(claimed)
    return result


def handler(_event, _context):
    now = datetime.now(UTC)
    lower, upper = utc_text(now), utc_text(now + timedelta(hours=24))
    store = get_store()
    candidates = [loan for loan in store.list() if eligible(loan, lower, upper)]
    result = {"mode": "preview", "kandidat": len(candidates), "awalUtc": lower, "akhirUtc": upper}
    mode = os.environ.get("REMINDER_MODE")
    if mode == "SNS":
        return notify_sns(store, candidates, result, _context)
    if mode != "SEND":
        return result

    sender = os.environ["SES_FROM_EMAIL"]
    client = boto3.client("sesv2", region_name=os.environ.get("SES_REGION") or None, config=CLIENT_CONFIG)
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
            if rejected(error):
                store.finish_reminder(loan, claim)
                log.warning("SES menolak permintaan untuk %s.", loan["id"])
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
