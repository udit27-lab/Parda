"""Masking and restoring: tokens for identifiers and names, one secret multiplier for money.

How the numbers work
--------------------
Every money amount in a file is multiplied by the same secret factor k (for example 3.718204).
Anything an AI computes by adding, subtracting, averaging or taking percentages of those amounts
is also exactly k times the real answer, so dividing by k gives the real answer back.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from . import detect as D

TOKEN_KINDS = ["PERSON", "ORG", "PAN", "GSTIN", "TAN", "AADHAAR", "IFSC", "ACCT", "PHONE", "EMAIL", "UPI", "NUM"]
TOKEN_RE = re.compile(r"\b(" + "|".join(TOKEN_KINDS) + r")[ _\-]?(\d{3,})\b")

NAME_STOPWORDS = {
    "cash", "self", "na", "n/a", "nil", "none", "total", "others", "other", "misc", "miscellaneous",
    "salary", "sundry", "opening balance", "closing balance", "bank charges", "interest", "gst", "tds",
}

MASKED_DECIMALS = 4  # extra precision kept in masked amounts so totals still tie after restoring


def keys_dir() -> Path:
    d = Path(os.environ.get("PARDA_HOME", Path.home() / ".parda")) / "keys"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_factor() -> Decimal:
    """A random multiplier between 1.5 and 9.5 with 6 decimals, e.g. 3.718204.

    It is not a whole number on purpose: with a whole number like 159, every masked amount
    would be divisible by 159 and anyone could find the factor.
    """
    micro = 1_500_000 + secrets.randbelow(8_000_001)
    return Decimal(micro) / Decimal(1_000_000)


# ------------------------------------------------------------------ number helpers

def parse_number(text: str):
    """'(1,00,000.50)' -> (Decimal('-100000.50'), style). None when text is not a plain number."""
    if text is None:
        return None
    m = D.NUMBER_RE.match(str(text))
    if not m:
        return None
    neg_sign, digits, close = m.group(1), m.group(2), m.group(3)
    if (neg_sign == "(") != (close == ")"):
        return None
    try:
        value = Decimal(digits.replace(",", ""))
    except InvalidOperation:
        return None
    if neg_sign:
        value = -value
    return value, number_style(text)


def number_style(text: str) -> dict:
    s = str(text)
    digits = re.search(D.NUMBER, s)
    raw = digits.group(0) if digits else s
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    if re.search(r"\d,\d{2},\d{3}", raw):
        grouping = "indian"
    elif "," in raw:
        grouping = "intl"
    else:
        grouping = None
    prefix = re.match(r"^\s*(\(|-)?\s*((?:₹|Rs\.?|INR)\s?)?", s, re.I)
    return {
        "decimals": decimals,
        "grouping": grouping,
        "paren": s.strip().startswith("("),
        "currency": (prefix.group(2) or "") if prefix else "",
        "suffix": "/-" if s.strip().endswith("/-") else "",
    }


def group_digits(int_part: str, grouping) -> str:
    if grouping == "indian" and len(int_part) > 3:
        head, tail = int_part[:-3], int_part[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        return ",".join(parts + [tail])
    if grouping == "intl":
        return f"{int(int_part):,}"
    return int_part


def format_number(value: Decimal, style: dict, max_decimals: int, min_decimals: int) -> str:
    q = Decimal(1).scaleb(-max_decimals)
    v = value.quantize(q, rounding=ROUND_HALF_UP)
    neg = v < 0
    s = f"{abs(v):f}"
    int_part, _, frac = s.partition(".")
    frac = frac.rstrip("0")
    if len(frac) < min_decimals:
        frac = frac.ljust(min_decimals, "0")
    out = group_digits(int_part, style.get("grouping"))
    if frac:
        out += "." + frac
    out = style.get("currency", "") + out + style.get("suffix", "")
    if neg:
        out = f"({out})" if style.get("paren") else "-" + out
    return out


# ------------------------------------------------------------------ the key

@dataclass
class Key:
    id: str
    source_name: str
    factor: Decimal
    created: float = field(default_factory=time.time)
    tokens: dict = field(default_factory=dict)          # token -> original value
    lookup: dict = field(default_factory=dict)          # normalised original -> token
    counters: dict = field(default_factory=dict)
    money_columns: list = field(default_factory=list)
    masked_amounts: set = field(default_factory=set)    # masked amounts, to recognise them in answers
    amount_originals: dict = field(default_factory=dict)  # masked amount -> the original digits, as written

    @classmethod
    def new(cls, source_name: str) -> "Key":
        return cls(id=time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2),
                   source_name=source_name, factor=new_factor())

    def to_json(self) -> str:
        return json.dumps({
            "parda_key_version": 1,
            "id": self.id,
            "source_name": self.source_name,
            "created": self.created,
            "factor": str(self.factor),
            "tokens": self.tokens,
            "money_columns": sorted(set(self.money_columns)),
            "masked_amounts": sorted(self.masked_amounts),
            "amount_originals": self.amount_originals,
        }, indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "Key":
        d = json.loads(text)
        k = cls(id=d["id"], source_name=d["source_name"], factor=Decimal(d["factor"]),
                created=d.get("created", 0), tokens=d["tokens"],
                money_columns=d.get("money_columns", []), masked_amounts=set(d.get("masked_amounts", [])),
                amount_originals=d.get("amount_originals", {}))
        return k

    def save(self, folder: Path | None = None) -> Path:
        path = (folder or keys_dir()) / f"{self.id}.parda-key.json"
        path.write_text(self.to_json(), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path


def list_keys() -> list[dict]:
    out = []
    for p in sorted(keys_dir().glob("*.parda-key.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({"id": d["id"], "source_name": d["source_name"], "created": d.get("created", 0),
                        "path": str(p)})
        except (OSError, ValueError, KeyError):
            continue
    return out


def load_key(key_id: str) -> Key:
    return Key.from_json((keys_dir() / f"{key_id}.parda-key.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ masking

def _norm(kind: str, value: str) -> str:
    v = value.strip()
    if kind in ("PERSON", "ORG"):
        return re.sub(r"\s+", " ", v).casefold()
    if kind in ("EMAIL", "UPI"):
        return v.casefold()
    return re.sub(r"[\s\-]", "", v).upper()


class Masker:
    """Pass 1: learn(...) on every cell to collect names. Pass 2: mask_*(...) to replace."""

    def __init__(self, key: Key, strict: bool = False):
        self.key = key
        self.strict = strict
        self.names: dict[str, str] = {}   # normalised name -> kind
        self._name_re = None
        self.report = {"counts": {}, "scaled_columns": [], "amounts_scaled": 0, "possible_misses": []}

    # ---- tokens
    def token(self, kind: str, original: str) -> str:
        norm = kind + ":" + _norm(kind, original)
        tok = self.key.lookup.get(norm)
        if tok:
            return tok
        n = self.key.counters.get(kind, 0) + 1
        self.key.counters[kind] = n
        tok = f"{kind}_{n:03d}"
        self.key.lookup[norm] = tok
        self.key.tokens[tok] = original.strip()
        self.report["counts"][kind] = self.report["counts"].get(kind, 0) + 1
        return tok

    # ---- names
    def learn_name(self, value: str):
        v = re.sub(r"\s+", " ", str(value or "")).strip(" .,;")
        if len(v) < 3 or v.casefold() in NAME_STOPWORDS or parse_number(v) or TOKEN_RE.fullmatch(v):
            return
        kind = "ORG" if D.COMPANY_HINT.search(v) else "PERSON"
        self.names.setdefault(v.casefold(), kind)
        self._name_re = None

    def learn_text(self, text: str):
        if not text:
            return
        for rx in (D.COMPANY_NAME, D.MS_NAME, D.HONORIFIC_NAME, D.PAYMENT_NAME):
            for m in rx.finditer(str(text)):
                self.learn_name(m.group(1))

    def _names_regex(self):
        if self._name_re is None and self.names:
            alts = sorted(self.names, key=len, reverse=True)
            self._name_re = re.compile(
                r"(?<!\w)(" + "|".join(re.escape(a).replace(r"\ ", r"\s+") for a in alts) + r")(?!\w)",
                re.IGNORECASE)
        return self._name_re

    # ---- money
    def scale(self, value: Decimal, original: str | None = None) -> Decimal:
        masked = (value * self.key.factor).quantize(Decimal(1).scaleb(-MASKED_DECIMALS), rounding=ROUND_HALF_UP)
        self.key.masked_amounts.add(str(masked.quantize(Decimal("0.01"))))
        if original is not None:
            self.key.amount_originals[f"{abs(masked)}|{number_style(original)['grouping'] or ''}"] = original
        self.report["amounts_scaled"] += 1
        return masked

    def mask_amount_text(self, text: str) -> str | None:
        parsed = parse_number(text)
        if not parsed:
            return None
        value, style = parsed
        digits = re.search(D.NUMBER, str(text)).group(0)
        return format_number(self.scale(value, digits), style, MASKED_DECIMALS, style["decimals"])

    # ---- text
    def mask_text(self, text: str) -> str:
        if text is None:
            return text
        s = str(text)
        if not s.strip():
            return s

        # protect tokens that are already in the text
        for kind, rx in D.ID_PATTERNS:
            def repl(m, kind=kind):
                whole = m.group(0)
                if TOKEN_RE.fullmatch(whole):
                    return whole
                if kind == "AADHAAR" and not D.aadhaar_valid(whole):
                    return whole
                if m.groups():
                    inner = m.group(1)
                    start = m.start(1) - m.start(0)
                    return whole[:start] + self.token(kind, inner) + whole[start + len(inner):]
                return self.token(kind, whole)
            s = rx.sub(repl, s)

        rx = self._names_regex()
        if rx:
            def name_repl(m):
                name = re.sub(r"\s+", " ", m.group(1))
                return self.token(self.names.get(name.casefold(), "PERSON"), name)
            s = rx.sub(name_repl, s)

        def money(m):
            raw = m.group("a") or m.group("b")
            value = Decimal(raw.replace(",", ""))
            style = number_style(raw)
            new = format_number(self.scale(value, raw), style, MASKED_DECIMALS, style["decimals"])
            return m.group(0).replace(raw, new, 1)
        s = D.CURRENCY_IN_TEXT.sub(money, s)

        for m in re.finditer(r"(?<![\w.,])\d{9,18}(?![\w.,])", s):
            if self.strict:
                s = s.replace(m.group(0), self.token("NUM", m.group(0)), 1)
            elif len(self.report["possible_misses"]) < 50:
                self.report["possible_misses"].append(m.group(0)[:2] + "…" + m.group(0)[-2:])
        return s

    # ---- one table cell
    def column_role(self, header: str) -> str | None:
        h = str(header or "")
        if D.is_aadhaar_header(h):
            return "aadhaar"
        if D.is_account_header(h):
            return "account"
        if D.is_name_header(h):
            return "name"
        if D.is_money_header(h):
            return "money"
        return None

    def mask_cell_text(self, value: str, role: str | None) -> str:
        if value is None or str(value).strip() == "":
            return value
        v = str(value)
        if role == "money":
            masked = self.mask_amount_text(v)
            if masked is not None:
                return masked
        if role == "account" and re.fullmatch(r"\s*'?\d[\d \-]{4,20}\d\s*", v):
            return self.token("ACCT", v.strip().lstrip("'"))
        if role == "aadhaar" and re.fullmatch(r"\s*\d[\d \-]{10,14}\d\s*", v):
            return self.token("AADHAAR", v.strip())
        if role == "name" and not TOKEN_RE.fullmatch(v.strip()):
            name = re.sub(r"\s+", " ", v).strip(" .,;")
            if name.casefold() not in NAME_STOPWORDS and len(name) >= 3 and not parse_number(name):
                return self.token(self.names.get(name.casefold(), "PERSON"), name)
        return self.mask_text(v)


# ------------------------------------------------------------------ restoring

class Restorer:
    def __init__(self, key: Key):
        self.key = key
        self.report = {"tokens_restored": 0, "amounts_restored": [], "unknown_tokens": [], "left_unchanged": []}

    def unscale(self, value: Decimal) -> Decimal:
        return (value / self.key.factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def restore_amount_text(self, text: str, keep_cents: bool = True) -> str | None:
        parsed = parse_number(text)
        if not parsed:
            return None
        value, style = parsed
        real = self.unscale(value)
        exact = self.key.amount_originals.get(
            f"{abs(value.quantize(Decimal(1).scaleb(-MASKED_DECIMALS)))}|{style['grouping'] or ''}")
        if exact is not None and Decimal(exact.replace(",", "")) == abs(real):
            out = style.get("currency", "") + exact + style.get("suffix", "")
            if real < 0:
                out = f"({out})" if style.get("paren") else "-" + out
        else:
            whole = real == real.to_integral_value()
            out = format_number(real, style, 2, 2 if style["decimals"] and (keep_cents or not whole) else 0)
        if len(self.report["amounts_restored"]) < 500:
            self.report["amounts_restored"].append([str(text).strip(), out])
        return out

    def _is_known_masked(self, raw: str) -> bool:
        try:
            v = Decimal(raw.replace(",", "")).quantize(Decimal("0.01"))
        except InvalidOperation:
            return False
        return str(v) in self.key.masked_amounts

    def restore_tokens(self, s: str) -> str:
        def repl(m):
            tok = f"{m.group(1)}_{m.group(2)}"
            if tok in self.key.tokens:
                self.report["tokens_restored"] += 1
                return self.key.tokens[tok]
            if tok not in self.report["unknown_tokens"]:
                self.report["unknown_tokens"].append(tok)
            return m.group(0)
        return TOKEN_RE.sub(repl, s)

    def restore_text(self, text: str, all_numbers: bool = False) -> str:
        if text is None:
            return text
        s = str(text)

        def money(m):
            raw = m.group("a") or m.group("b")
            new = self.restore_amount_text(raw, keep_cents=False)
            return m.group(0).replace(raw, new, 1)

        # numbers first, while tokens (which contain digits) are still in place
        pieces, last = [], 0
        for m in D.CURRENCY_IN_TEXT.finditer(s):
            pieces.append(s[last:m.start()])
            pieces.append(money(m))
            last = m.end()
        pieces.append(s[last:])
        s = "".join(pieces)

        def bare(m):
            raw = m.group("n")
            before = s[max(0, m.start() - 1):m.start()]
            if before == "_":
                return raw
            if not (all_numbers or self._is_known_masked(raw)):
                if len(raw.replace(",", "").split(".")[0]) >= 3 and len(self.report["left_unchanged"]) < 50:
                    self.report["left_unchanged"].append(raw)
                return raw
            return self.restore_amount_text(raw, keep_cents=False)
        # bare numbers that are exact copies of masked amounts (or all numbers, if asked)
        s = _sub_outside_currency(s, bare)
        return self.restore_tokens(s)

    def restore_cell_text(self, value: str, is_money_col: bool) -> str:
        if value is None or str(value).strip() == "":
            return value
        if is_money_col:
            out = self.restore_amount_text(str(value))
            if out is not None:
                return out
        return self.restore_text(str(value))

    def is_money_header(self, header: str) -> bool:
        h = str(header or "").strip()
        return h in self.key.money_columns or D.is_money_header(h)


def _sub_outside_currency(s: str, fn) -> str:
    """Apply fn to bare numbers, skipping ones that sit right after ₹/Rs/INR (already done)."""
    out, last = [], 0
    for m in D.BARE_NUMBER_IN_TEXT.finditer(s):
        prefix = s[max(0, m.start() - 4):m.start()]
        if re.search(r"(₹|Rs\.?|INR)\s?$", prefix, re.I) or re.match(r"\s?(rupees|/-)", s[m.end():m.end() + 8], re.I):
            continue
        out.append(s[last:m.start()])
        out.append(fn(m))
        last = m.end()
    out.append(s[last:])
    return "".join(out)
