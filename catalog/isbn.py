import re

from django.core.exceptions import ValidationError


def normalize_isbn(value):
    """Return the canonical ISBN-13 and its ISBN-10 equivalent, if any."""
    raw = re.sub(r"[\s\-‐‑–]", "", value or "").upper()
    if not raw:
        return "", ""
    if re.fullmatch(r"[0-9]{9}[0-9X]", raw):
        numbers = [int(char) for char in raw[:9]] + [10 if raw[-1] == "X" else int(raw[-1])]
        if sum((10 - index) * digit for index, digit in enumerate(numbers)) % 11 == 0:
            prefix = "978" + raw[:9]
            return prefix + str(_check13(prefix)), raw
    if re.fullmatch(r"[0-9]{13}", raw) and raw.startswith(("978", "979")):
        if not raw.startswith("9790") and _check13(raw[:12]) == int(raw[-1]):
            return raw, _equivalent10(raw)
    raise ValidationError("Geçerli bir ISBN-10 veya ISBN-13 girin.")


def _check13(prefix):
    return -sum(int(digit) * (1 if index % 2 == 0 else 3)
                for index, digit in enumerate(prefix)) % 10


def _equivalent10(isbn13):
    if not isbn13.startswith("978"):
        return ""
    prefix = isbn13[3:12]
    check = -sum((10 - index) * int(digit) for index, digit in enumerate(prefix)) % 11
    return prefix + ("X" if check == 10 else str(check))
