"""Rules that find Indian identifiers, names and money columns. No AI, only patterns and checksums."""

import re

# ---------------------------------------------------------------- checksums

_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_VERHOEFF_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_ok(number: str) -> bool:
    """True when the digits pass the Verhoeff check that Aadhaar numbers use."""
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_digit(number: str) -> str:
    """The check digit to append to number (used to make fake test data)."""
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[(i + 1) % 8][int(ch)]]
    return str(_VERHOEFF_INV[c])


_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14: str) -> str:
    """The 15th (check) character of a GSTIN."""
    total = 0
    for i, ch in enumerate(first14.upper()):
        product = _GST_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GST_CHARS[(36 - total % 36) % 36]


def gstin_ok(gstin: str) -> bool:
    g = gstin.upper()
    return len(g) == 15 and gstin_check_char(g[:14]) == g[14]


# ---------------------------------------------------------------- identifiers
# Order matters: longer IDs first (a GSTIN contains a PAN), emails before UPI IDs.

ID_PATTERNS = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+\b")),
    ("UPI", re.compile(r"\b[A-Za-z0-9._\-]{2,}@[A-Za-z]{2,}\b(?!\.)")),
    ("GSTIN", re.compile(r"\b[0-3][0-9][A-Za-z]{5}[0-9]{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]\b")),
    ("PAN", re.compile(r"\b[A-Za-z]{3}[ABCFGHLJPTKabcfghljptk][A-Za-z][0-9]{4}[A-Za-z]\b")),
    ("TAN", re.compile(r"\b[A-Za-z]{4}[0-9]{5}[A-Za-z]\b")),
    ("IFSC", re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b")),
    ("ACCT", re.compile(r"(?i)\b(?:a/c|acct|account|ac)\b\.?\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d[\d \-]{6,20}\d)")),
    ("AADHAAR", re.compile(r"\b[2-9][0-9]{3}[ \-]?[0-9]{4}[ \-]?[0-9]{4}\b")),
    ("PHONE", re.compile(r"(?<![\w.+])(?:\+91[ \-]?|0)?[6-9][0-9]{4}[ \-]?[0-9]{5}(?!\d|\.\d)")),
]


def aadhaar_valid(text: str) -> bool:
    digits = re.sub(r"\D", "", text)
    return len(digits) == 12 and verhoeff_ok(digits)


# ---------------------------------------------------------------- names

HONORIFIC_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Shri|Smt|Kum|Dr|Sri)\.?\s+((?:[A-Z][a-z]+\.?\s?){1,3})")
COMPANY_NAME = re.compile(
    r"\b(?:M/s\.?\s+)?((?:[A-Z][A-Za-z&]+\s){1,4}"
    r"(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|LLP|Traders|Enterprises|Industries|"
    r"Associates|Solutions|Technologies|& Co\.?|and Co\.?))")
MS_NAME = re.compile(r"\bM/s\.?\s+((?:[A-Z][A-Za-z&]+\s?){1,4})")
PAYMENT_NAME = re.compile(
    r"\b(?:NEFT|IMPS|RTGS|UPI)\b[^A-Za-z]{0,20}(?:(?:TO|FROM|BY|to|from|by)\s+)?"
    r"((?:[A-Z][a-z]+|[A-Z]{2,})(?:\s(?:[A-Z][a-z]+|[A-Z]{2,})){1,2})")

LABEL_NAME = re.compile(
    r"(?:\b(?:Name|Employee(?:\s+Name)?|Payee|Beneficiary|Party(?:\s+Name)?|Vendor(?:\s+Name)?|"
    r"Customer(?:\s+Name)?|Account\s+Holder|Proprietor|Director|Dear)\s*[:\-]\s*"
    r"|\b(?:slip|statement|invoice|bill|receipt|advice)\s+(?:for|to)\s+"
    r"|\b(?:paid|payable|issued|billed|transferred)\s+to\s+)"
    r"((?:[A-Z][a-z]+|[A-Z]{2,})(?:\s(?:[A-Z][a-z]+|[A-Z]{2,})){1,3})")

# ---------------------------------------------------------------- columns

NAME_HEADER = re.compile(
    r"(?i)\b(name|vendor|party|customer|employee|payee|beneficiary|supplier|client|"
    r"deductee|holder|contact person|proprietor|director)\b")
NOT_NAME_HEADER = re.compile(r"(?i)\b(bank name|file name|item|product|branch|city|state|scheme)\b")
ACCOUNT_HEADER = re.compile(r"(?i)(a/c|acct|account\s*(no|num|number|#)?|bank\s*account)")
NOT_ACCOUNT_HEADER = re.compile(r"(?i)(account\s*(name|head|type|holder)|ledger)")
AADHAAR_HEADER = re.compile(r"(?i)\b(aadhaar|aadhar|uid)\b")

MONEY_HEADER = re.compile(
    r"(?i)(amount|amt|value|total|debit|credit|balance|gst|cgst|sgst|igst|tds|tax|salary|gross|"
    r"\bnet\b|basic|hra|\bctc\b|allowance|bonus|\bpay\b|payable|receivable|price|cost|fee|charges|"
    r"withdrawal|deposit|revenue|expense|income|reimburse|deduction|\bmrp\b|\bsum\b|spend|spent|outstanding|\bdue\b|owed|aggregate|₹|\brs\b|\binr\b)")
NOT_MONEY_HEADER = re.compile(
    r"(?i)(%|percent|gstin|\bpan\b|\brate\b|qty|quantity|count|\bno\b|number|\bid\b|date|days|year|month|"
    r"hsn|sac|code|ratio|units)")


def is_name_header(h: str) -> bool:
    return bool(h) and bool(NAME_HEADER.search(h)) and not NOT_NAME_HEADER.search(h)


def is_account_header(h: str) -> bool:
    return bool(h) and bool(ACCOUNT_HEADER.search(h)) and not NOT_ACCOUNT_HEADER.search(h)


def is_aadhaar_header(h: str) -> bool:
    return bool(h) and bool(AADHAAR_HEADER.search(h))


def is_money_header(h: str) -> bool:
    return bool(h) and bool(MONEY_HEADER.search(h)) and not NOT_MONEY_HEADER.search(h)


COMPANY_HINT = re.compile(
    r"(?i)\b(pvt|private|ltd|limited|llp|traders|enterprises|industries|associates|solutions|"
    r"technologies|co\.|corp|bank|services|agency|stores)\b")

# ---------------------------------------------------------------- numbers

# A number written as 1,00,000.50 or 100000.50 or 1,000,000
NUMBER = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
NUMBER_RE = re.compile(rf"^\s*(-|\()?\s*(?:₹|Rs\.?|INR)?\s*({NUMBER})\s*(\))?\s*(?:/-)?\s*$", re.I)
# A rupee amount inside text: ₹ 5,000 / Rs. 5000 / INR 5,000.00 / 5,000 rupees
CURRENCY_IN_TEXT = re.compile(
    rf"(?:(?P<pre>₹|\bRs\.?|\bINR)\s?(?P<a>-?(?:{NUMBER})))|(?:(?P<b>{NUMBER})\s?(?P<post>rupees|/-))",
    re.I)
BARE_NUMBER_IN_TEXT = re.compile(rf"(?<![\w.,])(?P<n>{NUMBER})(?![\w%]|[.,]\d)")
