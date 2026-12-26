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

TOKEN_KINDS = ["PERSON", "ORG", "PAN", "GSTIN", "TAN", "AADHAAR", "IFSC", "ACCT", "PHONE", "EMAIL", "UPI",
               "CARD", "CIN", "REF", "WORDS", "NUM"]
_KINDS = "|".join(TOKEN_KINDS)
# PERSON_001, PERSON 001, PERSON-1 (capitals), or person_001 (any case, underscore only)
TOKEN_RE = re.compile(rf"(?:({_KINDS})[ _\-]?(\d{{1,4}})|\b((?i:{_KINDS}))_(\d{{1,4}}))\b")
MONEY_WORDS = re.compile(
    r"(?i)(balance|total|amount|payable|paid|\bnet\b|gross|salary|\bctc\b|\bgst\b|\btds\b|\btax\b|cost|"
    r"price|\bfee|value|spen[dt]|revenue|expense|income|outstanding|\bdue\b|withdrawn|deposited|credited|"
    r"debited|refund|claim|invoice|bill|budget|profit|loss|margin)[^.\n|%]{0,30}$")
UNITS = {"lakh": Decimal(10**5), "lac": Decimal(10**5), "l": Decimal(10**5), "crore": Decimal(10**7),
         "cr": Decimal(10**7), "k": Decimal(10**3), "thousand": Decimal(10**3), "million": Decimal(10**6),
         "mn": Decimal(10**6), "billion": Decimal(10**9), "bn": Decimal(10**9)}
UNIT_AFTER = re.compile(r"\s?(lakhs?|lacs?|crores?|cr|L|k|thousand|million|mn|billion|bn)\b", re.IGNORECASE)
COUNT_WORDS = re.compile(
    r"(?i)^\s*(invoices?|rows?|entries|vendors?|employees?|items?|transactions?|days?|months?|years?|"
    r"parties|people|times|units|pcs|nos?\b|%)")

NAME_STOPWORDS = {
    "cash", "self", "na", "n/a", "nil", "none", "total", "others", "other", "misc", "miscellaneous",
    "salary", "sundry", "opening balance", "closing balance", "bank charges", "interest", "gst", "tds",
}

# words that patterns can catch next to a name but are not part of it
_EDGE = r"(?:TO|FROM|BY|FOR|NEFT|IMPS|RTGS|UPI|MS|M/S|PAN|GSTIN|TAN|IFSC|UID|AADHAAR|ID|NO|A/C|ACCT|REF|DR|CR)"
_EDGE_WORDS_START = re.compile(rf"^(?:{_EDGE}\.?\s+)+", re.IGNORECASE)
_EDGE_WORDS_END = re.compile(rf"(?:\s+{_EDGE}\.?)+$", re.IGNORECASE)

MASKED_DECIMALS = 4  # extra precision kept in masked amounts so totals still tie after restoring


def keys_dir() -> Path:
    d = Path(os.environ.get("PARDA_HOME", Path.home() / ".parda")) / "keys"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_factor() -> Decimal:
    """A random multiplier between 101 and 999 with 6 decimals, e.g. 158.734912.

    Big, so that if the AI rounds a masked amount to whole rupees, dividing back is still exact
    to the paisa. Not a whole number, so masked amounts don't all divide evenly by it.
    """
    micro = 101_000_000 + secrets.randbelow(898_000_001)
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
    tail = re.search(rf"(?:{D.NUMBER})\)?(.*?)\s*$", s)
    suffix = tail.group(1) if tail else ""
    return {
        "decimals": decimals,
        "grouping": grouping,
        "paren": s.strip().startswith("("),
        "currency": (prefix.group(2) or "") if prefix else "",
        "suffix": suffix if re.fullmatch(r"\s*(?:/-|(?i:dr|cr)\.?)?", suffix) else "",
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
        v = _EDGE_WORDS_START.sub("", v)
        v = _EDGE_WORDS_END.sub("", v).strip(" .,;")
        if len(v) < 3 or v.casefold() in NAME_STOPWORDS or parse_number(v) or TOKEN_RE.fullmatch(v):
            return
        kind = "ORG" if D.COMPANY_HINT.search(v) else "PERSON"
        self.names.setdefault(v.casefold(), kind)
        self._name_re = None

    def learn_text(self, text: str):
        if not text:
            return
        t = str(text)
        for m in D.COMPANY_NAME.finditer(t):
            # "DIRECTORS OF NIRMAL PHARMA PRIVATE LIMITED" -> "NIRMAL PHARMA PRIVATE LIMITED"
            self.learn_name(re.split(r"(?i)\b(?:of|the|for|to|by|at|in|from|with)\s+", m.group(1))[-1])
        for rx in (D.MS_NAME, D.HONORIFIC_NAME, D.PAYMENT_NAME, D.LABEL_NAME, D.EMAIL_HEADER_NAME, D.SIGNOFF_NAME):
            for m in rx.finditer(t):
                self.learn_name(m.group(1))
        for name in D.narration_names(t):
            self.learn_name(name)

    def _names_regex(self):
        if self._name_re is None and self.names:
            alts = sorted(self.names, key=len, reverse=True)
            self._name_re = re.compile(
                r"(?<!\w)(" + "|".join(re.escape(a).replace(r"\ ", r"[ \t]+") for a in alts) + r")(?!\w)",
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
                if kind == "CARD" and not D.luhn_ok(whole):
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
                name = re.sub(r"[ \t]+", " ", m.group(1))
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
        if D.is_id_header(h):
            return "idnum"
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
        raw = str(value)
        lead, core, trail = re.match(r"^(\s*)(.*?)(\s*)$", raw, re.S).groups()
        return lead + self._mask_cell_core(core, role) + trail

    def _mask_cell_core(self, v: str, role: str | None) -> str:
        if role == "money":
            masked = self.mask_amount_text(v)
            if masked is not None:
                return masked
        if role == "account" and re.fullmatch(r"\s*'?\d[\d \-]{4,20}\d\s*", v):
            return self.token("ACCT", v.strip().lstrip("'"))
        if role == "aadhaar" and re.fullmatch(r"\s*\d[\d \-]{10,14}\d\s*", v):
            return self.token("AADHAAR", v.strip())
        if role == "idnum" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 \-/]{3,30}", v.strip()) and re.search(r"\d", v):
            return self.token("REF", v.strip())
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

    def restore_in_unit(self, raw: str, unit: str) -> str:
        """'₹9.4 crore' style amounts: undo the multiplier but keep the unit and enough decimals."""
        value = Decimal(raw.replace(",", ""))
        mult = UNITS[unit.lower().rstrip("s")] if unit.lower().rstrip("s") in UNITS else UNITS[unit.lower()]
        real = value * mult / self.key.factor
        out_val = real / mult
        digits = max(2, len(raw.split(".")[1]) if "." in raw else 0)
        # keep about 4 significant figures after any leading zeros
        if out_val != 0 and abs(out_val) < 1:
            lead = -abs(out_val).adjusted()
            digits = max(digits, lead + 3)
        out = format_number(out_val, number_style(raw), digits, 0)
        if len(self.report["amounts_restored"]) < 500:
            self.report["amounts_restored"].append([f"{raw} {unit}", f"{out} {unit}"])
        return out

    def _is_known_masked(self, raw: str) -> bool:
        try:
            v = Decimal(raw.replace(",", "")).quantize(Decimal("0.01"))
        except InvalidOperation:
            return False
        return str(v) in self.key.masked_amounts

    def restore_tokens(self, s: str) -> str:
        def repl(m):
            kind, digits = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            tok = f"{kind.upper()}_{int(digits):03d}"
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
        lines = str(text).split("\n")
        out, i = [], 0
        while i < len(lines):
            # a markdown table: header line, then a |---| line, then rows
            if (lines[i].lstrip().startswith("|") and i + 1 < len(lines)
                    and re.fullmatch(r"\s*\|?[\s:\-|]+\|?\s*", lines[i + 1]) and "-" in lines[i + 1]):
                headers = [c.strip(" *") for c in lines[i].strip().strip("|").split("|")]
                money = [self.is_money_header(h) for h in headers]
                out += [self.restore_tokens(lines[i]), lines[i + 1]]
                i += 2
                while i < len(lines) and lines[i].lstrip().startswith("|"):
                    out.append(self._restore_table_row(lines[i], money))
                    i += 1
                continue
            out.append(self._restore_line(lines[i], all_numbers))
            i += 1
        return "\n".join(out)

    def _restore_table_row(self, line: str, money: list) -> str:
        lead = line[:len(line) - len(line.lstrip())]
        body = line.strip()
        cells = body.strip("|").split("|")
        new = []
        for j, cell in enumerate(cells):
            core = cell.strip()
            bare = core.strip("*")
            if j < len(money) and money[j] and bare:
                r = self.restore_amount_text(bare, keep_cents=False)
                if r is not None:
                    cell = cell.replace(bare, r, 1)
                    new.append(cell)
                    continue
            new.append(self._restore_line(cell, False))
        res = "|".join(new)
        if body.startswith("|"):
            res = "|" + res
        if body.endswith("|") and len(body) > 1:
            res = res + "|"
        return self.restore_tokens(lead + res)

    def _restore_line(self, s: str, all_numbers: bool) -> str:
        def money(m):
            raw = m.group("a") or m.group("b")
            unit = UNIT_AFTER.match(s, m.end())
            if unit:
                new = self.restore_in_unit(raw, unit.group(1))
            else:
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
            if s[max(0, m.start() - 1):m.start()] == "_":
                return raw
            plain = raw.replace(",", "")
            looks_like_money = ("," in raw or "." in raw or len(plain) >= 5)
            in_context = (looks_like_money and MONEY_WORDS.search(s[max(0, m.start() - 40):m.start()])
                          and not COUNT_WORDS.match(s[m.end():m.end() + 14]))
            if all_numbers or self._is_known_masked(raw) or in_context:
                return self.restore_amount_text(raw, keep_cents=False)
            if len(plain.split(".")[0]) >= 3 and len(self.report["left_unchanged"]) < 50:
                self.report["left_unchanged"].append(raw)
            return raw
        s = _sub_outside_currency(s, bare)
        return self.restore_tokens(s)

    def restore_cell_text(self, value: str, is_money_col: bool) -> str:
        if value is None or str(value).strip() == "":
            return value
        lead, core, trail = re.match(r"^(\s*)(.*?)(\s*)$", str(value), re.S).groups()
        return lead + self._restore_cell_core(core, is_money_col) + trail

    def _restore_cell_core(self, value: str, is_money_col: bool) -> str:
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
