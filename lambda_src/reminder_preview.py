"""Uji seleksi kandidat pengingat tanpa mengirim email atau mengubah data."""

from datetime import UTC, datetime, timedelta

from loan_api import get_store, utc_text


def handler(_event, _context):
    now = datetime.now(UTC)
    lower = utc_text(now)
    upper = utc_text(now + timedelta(hours=24))
    candidates = sum(
        1 for loan in get_store().list()
        if "waktuKembali" not in loan
        and "pengingatTerkirimPada" not in loan
        and lower < loan["batasKembali"] <= upper
    )
    return {"mode": "preview", "kandidat": candidates, "awalUtc": lower, "akhirUtc": upper}
