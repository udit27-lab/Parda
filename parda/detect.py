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
# Order matters: longer IDs first (a GSTIN contains a PAN), emails before UPI IDs, cards before phones.

_NUMWORD = (r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
            r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
            r"hundred|thousand|lakhs?|lacs?|crores?|and|paise")

ID_PATTERNS = [
    ("WORDS", re.compile(rf"(?i)\b(?:rupees|inr|rs\.?)\s+(?:(?:{_NUMWORD})[\s,\-]+){{2,40}}only\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+\b")),
    ("UPI", re.compile(r"\b[A-Za-z0-9._\-]{2,}@[A-Za-z]{2,}\b(?!\.)")),
    ("CARD", re.compile(r"(?<![\d.,])(?:\d{4}[ \-]?){3}\d{1,7}(?![\d.,])")),
    ("GSTIN", re.compile(r"\b[0-3][0-9][A-Za-z]{5}[0-9]{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]\b")),
    ("CIN", re.compile(r"\b[LUlu][0-9]{5}[A-Za-z]{2}[0-9]{4}[A-Za-z]{3}[0-9]{6}\b")),
    ("PAN", re.compile(r"\b[A-Za-z]{3}[ABCFGHLJPTKabcfghljptk][A-Za-z][0-9]{4}[A-Za-z]\b")),
    ("TAN", re.compile(r"\b[A-Za-z]{4}[0-9]{5}[A-Za-z]\b")),
    ("IFSC", re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b")),
    ("REF", re.compile(r"\b[A-Z]{4}[RHN0-9][0-9]{8,22}\b")),   # bank UTR numbers like HDFCR5202611...
    ("REF", re.compile(
        r"(?i)\b(?:customer|client|cif|crn|folio|policy|member|uan|esic|esi|pf|din|ckyc|demat|dp|utr|txn|"
        r"transaction|reference|ref)\b\.?\s*(?:id|no\.?|number|num|#|code)?\s*[:#\-]?\s*"
        r"([A-Za-z0-9][A-Za-z0-9\-/]{4,24}[0-9])\b")),
    ("ACCT", re.compile(r"(?i)\b(?:a/c|acct|account|ac)\b\.?\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d[\d \-]{6,20}\d)")),
    ("AADHAAR", re.compile(r"\b[2-9][0-9]{3}[ \-]?[0-9]{4}[ \-]?[0-9]{4}\b")),
    ("PHONE", re.compile(r"(?<![\w.+])(?:\+91[ \-]?|0)?[6-9][0-9]{4}[ \-]?[0-9]{5}(?!\d|\.\d)")),
    ("PHONE", re.compile(r"(?<![\w.+])(?:\+91[ \-]?|0)[0-9]{2,4}[ \-][0-9]{3,4}[ \-]?[0-9]{4}(?![\d.])")),
]


def aadhaar_valid(text: str) -> bool:
    digits = re.sub(r"\D", "", text)
    return len(digits) == 12 and verhoeff_ok(digits)


def luhn_ok(text: str) -> bool:
    digits = re.sub(r"\D", "", text)
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


# ---------------------------------------------------------------- names
_W = r"(?:[A-Z][a-z]+|[A-Z]{2,})"          # one name word: Rajesh or RAJESH
_WORDS = rf"{_W}(?: {_W}){{1,3}}"          # 2 to 4 words on one line

HONORIFIC_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Shri|Smt|Kum|Dr|Sri|CA|CS|CMA|Adv|Er|Prof|Capt|Col)\.?[ ]+"
    rf"({_W}(?: {_W}){{0,3}})")
COMPANY_NAME = re.compile(
    r"\b(?:M/s\.?\s+)?((?:[A-Z][A-Za-z&.]*[ ]){1,4}"
    r"(?i:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|LLP|Traders|Enterprises|Industries|"
    r"Associates|Solutions|Technologies|& Co\b\.?|and Co\b\.?))")
MS_NAME = re.compile(r"\bM/s\.?[ ]+((?:[A-Z][A-Za-z&]+[ ]?){1,4})")
PAYMENT_NAME = re.compile(
    r"\b(?:NEFT|IMPS|RTGS|UPI)\b[^A-Za-z\n]{0,20}(?:(?:TO|FROM|BY|to|from|by)[ ]+)?"
    rf"({_W}(?: {_W}){{1,2}})")
LABEL_NAME = re.compile(
    r"(?:\b(?:Name|Employee(?: Name)?|Payee|Beneficiary|Party(?: Name)?|Vendor(?: Name)?|Customer(?: Name)?|"
    r"Account Holder|Proprietor|Director|Signatory|Prepared by|Approved by|Checked by|Attn|Attention|Dear)"
    r"[ ]*[:\-][ ]*"
    r"|\b(?:slip|statement|invoice|bill|receipt|advice)[ ]+(?:for|to)[ ]+"
    r"|\b(?:paid|payable|issued|billed|transferred)[ ]+to[ ]+)"
    rf"({_WORDS})")
EMAIL_HEADER_NAME = re.compile(r"(?m)^(?:From|To|Cc|Bcc|Reply-To)[ ]*:[ ]*([A-Za-z][A-Za-z .']{2,60}?)[ ]*<")
SIGNOFF_NAME = re.compile(
    r"(?im)^[ \t]*(?:thanks|thank you|regards|warm regards|best regards|kind regards|thanks (?:&|and) regards|"
    r"sincerely|yours (?:sincerely|faithfully|truly))[ ,.!]*\n[ \t]*([A-Z][a-z]+(?: [A-Z][a-z]+){0,3})[ \t]*$")

NARRATION_HINT = re.compile(r"(?i)\b(NEFT|IMPS|RTGS|UPI|MMT|TRF|TRANSFER|CHQ|CLG)\b")
NARRATION_STOP = {
    "by", "to", "from", "transfer", "neft", "imps", "rtgs", "upi", "mmt", "trf", "payment", "pay", "salary",
    "credit", "debit", "reversal", "charges", "interest", "self", "cash", "atm", "pos", "ach", "nach", "inb",
    "mob", "mobile", "banking", "sent", "received", "refund", "bill", "fund", "funds", "transfr", "a/c", "ac",
    "being", "paid", "for", "the", "of", "and", "inward", "outward", "cms", "ecs", "chq", "clg",
}


def narration_names(text: str):
    """Names inside bank narrations like 'NEFT*HDFC0001234*N123*RAJESH KUMAR SHARMA'."""
    if not text or not NARRATION_HINT.search(text):
        return []
    found = []
    for seg in re.split(r"[*/|\\]", text):
        seg = seg.strip(" -:.")
        if not re.fullmatch(r"[A-Za-z][A-Za-z.&' ]{2,60}", seg):
            continue
        words = seg.split()
        if not 2 <= len(words) <= 5:
            continue
        if all(w.lower().strip(".") in NARRATION_STOP for w in words):
            continue
        while words and words[0].lower().strip(".") in NARRATION_STOP:
            words = words[1:]
        if len(words) >= 2:
            found.append(" ".join(words))
    return found


# ---------------------------------------------------------------- columns

NAME_HEADER = re.compile(
    r"(?i)\b(name|vendor|party|customer|employee|payee|beneficiary|supplier|client|"
    r"deductee|holder|contact person|proprietor|director)\b")
NOT_NAME_HEADER = re.compile(r"(?i)\b(bank name|file name|item|product|branch|city|state|scheme)\b")
ACCOUNT_HEADER = re.compile(r"(?i)(a/c|acct|account\s*(no|num|number|#)?|bank\s*account)")
NOT_ACCOUNT_HEADER = re.compile(r"(?i)(account\s*(name|head|type|holder)|ledger)")
AADHAAR_HEADER = re.compile(r"(?i)\b(aadhaar|aadhar|uid)\b")
ID_HEADER = re.compile(
    r"(?i)\b(uan|esic|esi\s*no|pf\s*(no|number|a/c|account)|din|cin|folio|policy\s*(no|number)|customer\s*id|"
    r"client\s*id|cif|crn|card\s*(no|number)|passport|voter|licen[cs]e|ckyc|demat|member\s*id)\b")

MONEY_HEADER = re.compile(
    r"(?i)(amount|amt|value|total|debit|credit|balance|gst|cgst|sgst|igst|tds|tax|salary|gross|"
    r"\bnet\b|basic|hra|\bctc\b|allowance|bonus|\bpay\b|payable|receivable|price|cost|fee|charges|"
    r"withdrawal|deposit|revenue|expense|income|reimburse|deduction|\bmrp\b|\bsum\b|spend|spent|outstanding|\bdue\b|owed|aggregate|₹|\brs\b|\binr\b)")
NOT_MONEY_HEADER = re.compile(
    r"(?i)((?<!\d)\s?%|percent|gstin|\bpan\b|\buan\b|esic|\brate\b|qty|quantity|count|\bno\b|number|\bid\b|date|days|year|month|"
    r"hsn|sac|code|ratio|units)")


def is_name_header(h: str) -> bool:
    return bool(h) and bool(NAME_HEADER.search(h)) and not NOT_NAME_HEADER.search(h)


def is_account_header(h: str) -> bool:
    return bool(h) and bool(ACCOUNT_HEADER.search(h)) and not NOT_ACCOUNT_HEADER.search(h)


def is_aadhaar_header(h: str) -> bool:
    return bool(h) and bool(AADHAAR_HEADER.search(h))


def is_id_header(h: str) -> bool:
    return bool(h) and bool(ID_HEADER.search(h))


def is_money_header(h: str) -> bool:
    return bool(h) and bool(MONEY_HEADER.search(h)) and not NOT_MONEY_HEADER.search(h)


COMPANY_HINT = re.compile(
    r"(?i)\b(pvt|private|ltd|limited|llp|traders|enterprises|industries|associates|solutions|"
    r"technologies|co\.|& co|corp|bank|services|agency|stores|foods|pharma|logistics|steel)\b")

# ---------------------------------------------------------------- numbers

# A number written as 1,00,000.50 or 100000.50 or 1,000,000
NUMBER = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
NUMBER_RE = re.compile(rf"^\s*(-|\()?\s*(?:₹|Rs\.?|INR)?\s*({NUMBER})\s*(\))?\s*(?:/-)?\s*(?:Dr|Cr)?\.?\s*$", re.I)
# A rupee amount inside text: ₹ 5,000 / Rs. 5000 / INR 5,000.00 / 5,000 rupees
CURRENCY_IN_TEXT = re.compile(
    rf"(?:(?P<pre>₹|\bRs\.?|\bINR)\s?(?P<a>-?(?:{NUMBER})))|(?:(?P<b>{NUMBER})\s?(?P<post>rupees|/-))",
    re.I)
BARE_NUMBER_IN_TEXT = re.compile(rf"(?<![\w.,])(?P<n>{NUMBER})(?![\w%]|[.,]\d)")
