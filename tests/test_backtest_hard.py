"""Harder backtest (run on its own for a pass/fail list, or through pytest) on new invented files. Checks that nothing sensitive is left after masking and
that restored answers are right. Every value is made up."""

import csv, io, os, random, re, sys, tempfile, traceback
from collections import defaultdict
from decimal import Decimal as D

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["PARDA_HOME"] = tempfile.mkdtemp()
from parda.files import mask_file, restore_file, restore_pasted_text, mask_pasted_text  # noqa
from make_fake_data import fake_pan, fake_gstin, fake_aadhaar  # noqa
from parda.detect import verhoeff_digit  # noqa

rng = random.Random(77)
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


def leaks(name, masked_text, secrets):
    low = masked_text.lower()
    for s in secrets:
        variants = {s, s.replace(" ", ""), s.lower()}
        hit = [v for v in variants if v and v.lower() in low]
        check(f"{name}: hides '{s}'", not hit, masked_text[max(0, low.find(hit[0].lower()) - 60):low.find(hit[0].lower()) + 60] if hit else "")


def indian(v: D, dec=2) -> str:
    s = f"{abs(v):.{dec}f}"; i, _, f = s.partition(".")
    if len(i) > 3:
        head, tail = i[:-3], i[-3:]; parts = []
        while len(head) > 2: parts.insert(0, head[-2:]); head = head[:-2]
        if head: parts.insert(0, head)
        i = ",".join(parts + [tail])
    return ("-" if v < 0 else "") + i + ("." + f if f else "")


def num(s):
    s = re.sub(r"(?i)(₹|rs\.?|inr|\s|dr|cr)", "", str(s)).replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    return -D(s.strip("()")) if neg else D(s)


def run(name, fn):
    try:
        fn()
    except Exception as e:
        RESULTS.append((name, False, f"crashed: {type(e).__name__}: {e}\n{traceback.format_exc(limit=4)}"))


def acct(n=12):
    return str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(n - 1))


def luhn_card():
    digits = [4, 5, 3, 2] + [rng.randint(0, 9) for _ in range(11)]
    total = 0
    for i, d in enumerate(reversed(digits)):
        d2 = d * 2 if i % 2 == 0 else d
        total += d2 - 9 if d2 > 9 else d2
    digits.append((10 - total % 10) % 10)
    s = "".join(map(str, digits))
    return f"{s[:4]} {s[4:8]} {s[8:12]} {s[12:]}"


NAMES = ["Rajesh Kumar Sharma", "Lakshmi Narayanan", "Pooja Agarwal", "Imran Sheikh", "Deepa Menon",
         "Harpreet Singh Gill", "Anil Joseph", "Sunita Devi"]
FIRMS = ["Kaveri Agro Foods Pvt Ltd", "Sahyadri Steel Industries", "Bluewave Logistics LLP",
         "Nirmal Pharma Private Limited", "Ganga Sweets & Co"]


# ---------------------------------------------------------------- A. Excel bank statement, header in row 7, Dr/Cr suffix, all-caps narration
def bank_xlsx():
    from openpyxl import Workbook, load_workbook
    wb = Workbook(); ws = wb.active; ws.title = "Statement"
    holder = NAMES[0]; acc = acct(12)
    ws.append(["ICICI-STYLE BANK"]); ws.append([f"Account Name: {holder.upper()}"]); ws.append([f"Account Number: {acc}"])
    ws.append(["Customer ID: 554433221"]); ws.append(["IFSC: ICIC0004321"]); ws.append([])
    ws.append(["S No.", "Value Date", "Transaction Remarks", "Cheque Number", "Amount (INR)", "Balance (INR)"])
    secrets = [holder, acc, "ICIC0004321"]
    bal = D("185000.00"); spent = defaultdict(D)
    for i in range(30):
        who = rng.choice(NAMES[1:] + FIRMS); amt = D(rng.randint(100, 250000)) + D(rng.randint(0, 99)) / 100
        dr = rng.random() < 0.65; a2 = acct(rng.choice([11, 14]))
        if dr: bal -= amt; spent[who] += amt
        else: bal += amt
        style = rng.choice(["neft", "upi", "imps"])
        if style == "neft":
            remark = f"BY TRANSFER-NEFT*HDFC0001234*N{rng.randint(10**8, 10**9)}*{who.upper()}"
        elif style == "upi":
            remark = f"UPI/{rng.randint(10**11, 10**12)}/{who.upper()}/{who.split()[0].lower()}@oksbi/Payment"
        else:
            remark = f"MMT/IMPS/{rng.randint(10**11, 10**12)}/{who}/A/c {a2}"
        secrets += [who, a2]
        ws.append([i + 1, f"{rng.randint(1,30):02d}/11/2026", remark, "", f"{indian(amt)} {'Dr' if dr else 'Cr'}", f"{indian(bal)} Cr"])
    b = io.BytesIO(); wb.save(b); data = b.getvalue()
    name, masked, key, rep = mask_file("icici_nov.xlsx", data)
    m = load_workbook(io.BytesIO(masked)).active
    flat = "\n".join(" ".join(str(c) for c in r if c is not None) for r in m.iter_rows(values_only=True))
    leaks("bank-xlsx", flat, list(dict.fromkeys(secrets)))
    real_amounts = [r[4] for r in load_workbook(io.BytesIO(data)).active.iter_rows(min_row=8, values_only=True)]
    check("bank-xlsx: Dr/Cr amounts scaled", not any(a in flat for a in real_amounts[:10]), rep["scaled_columns"])
    # AI sums debits per party from the masked sheet, answers as chat text
    tot = defaultdict(D)
    for r in m.iter_rows(min_row=8, values_only=True):
        if str(r[4]).endswith("Dr"):
            party = re.findall(r"(?:PERSON|ORG)_\d+", str(r[2]))
            if party: tot[party[-1]] += num(r[4])
    ans = "Debits by party:\n" + "\n".join(f"- {t}: ₹{indian(v)}" for t, v in tot.items())
    back, _ = restore_pasted_text(ans, key)
    for who, v in spent.items():
        check(f"bank-xlsx: debit total for {who}", f"{who}: ₹{indian(v)}" in back or f"{who.upper()}: ₹{indian(v)}" in back, f"₹{indian(v)}")
    _, rest, _ = restore_file(name, masked, key)
    r1 = list(load_workbook(io.BytesIO(data)).active.iter_rows(values_only=True))
    r2 = list(load_workbook(io.BytesIO(rest)).active.iter_rows(values_only=True))
    # names come back in the spelling first seen, so compare ignoring capital letters
    norm = lambda row: tuple(str(x).casefold() if x is not None else None for x in row)
    diff = [(a, b) for a, b in zip(r1, r2) if norm(a) != norm(b)]
    check("bank-xlsx: file round trip (ignoring capitals in names)", not diff, diff[:2])


# ---------------------------------------------------------------- B. tax invoice as Word, with amount in words
def invoice_docx():
    import docx
    buyer, seller = FIRMS[0], FIRMS[1]
    g1, g2 = fake_gstin(rng), fake_gstin(rng)
    d = docx.Document()
    for line in ["TAX INVOICE", f"{seller}", f"GSTIN: {g2}   PAN: {g2[2:12]}", "Invoice No: SSI/2026-27/0457   Date: 14-11-2026",
                 f"Bill To: {buyer}", f"GSTIN: {g1}   Place of Supply: Karnataka (29)",
                 "Bank: HDFC Bank, A/c No. 50200012345678, IFSC HDFC0000123"]:
        d.add_paragraph(line)
    t = d.add_table(rows=1, cols=6)
    for j, h in enumerate(["Description", "HSN", "Qty", "Rate", "Taxable Value", "IGST 18%"]):
        t.cell(0, j).text = h
    rows = [("MS Plates 10mm", "7208", 12, D("4500"), D("54000"), D("9720")), ("TMT Bars", "7214", 8, D("5500"), D("44000"), D("7920"))]
    for r in rows:
        c = t.add_row().cells
        for j, v in enumerate(r):
            c[j].text = indian(v) if isinstance(v, D) else str(v)
    d.add_paragraph("Total Invoice Value: ₹1,15,640.00")
    d.add_paragraph("Amount in words: Rupees One Lakh Fifteen Thousand Six Hundred Forty Only")
    d.add_paragraph("For Sahyadri Steel Industries\nAuthorised Signatory: Deepa Menon")
    b = io.BytesIO(); d.save(b)
    name, masked, key, rep = mask_file("invoice.docx", b.getvalue())
    md = docx.Document(io.BytesIO(masked))
    flat = "\n".join(p.text for p in md.paragraphs) + "\n" + "\n".join(c.text for r in md.tables[0].rows for c in r.cells)
    leaks("invoice", flat, [buyer, seller, g1, g2, g2[2:12], "50200012345678", "HDFC0000123", "1,15,640", "54,000",
                            "9,720", "One Lakh Fifteen Thousand", "Deepa Menon"])
    check("invoice: HSN, qty and invoice number kept", "7208" in flat and "SSI/2026-27/0457" in flat, flat[:300])
    _, back, _ = restore_file(name, masked, key)
    bd = docx.Document(io.BytesIO(back))
    check("invoice: round trip", bd.paragraphs[7].text == "Total Invoice Value: ₹1,15,640.00" and bd.tables[0].cell(1, 4).text == "54,000.00",
          (bd.paragraphs[7].text, bd.tables[0].cell(1, 4).text))


# ---------------------------------------------------------------- C. GSTR-2B style CSV
def gstr2b():
    hdr = ["GSTIN of supplier", "Trade/Legal name", "Invoice number", "Invoice type", "Invoice Date",
           "Invoice Value(₹)", "Place of supply", "Rate(%)", "Taxable Value (₹)", "Integrated Tax(₹)",
           "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)", "ITC Availability"]
    rows = [hdr]; secrets = []; itc = defaultdict(D)
    for i in range(25):
        f = rng.choice(FIRMS); g = fake_gstin(rng); secrets += [g, f]
        tv = D(rng.randint(5000, 500000)); rate = rng.choice([5, 12, 18, 28])
        inter = rng.random() < 0.5
        igst = (tv * rate / 100).quantize(D("0.01")) if inter else D(0)
        cg = D(0) if inter else (tv * rate / 200).quantize(D("0.01"))
        itc[f] += igst + cg + cg
        rows.append([g, f, f"INV{rng.randint(100,999)}", "Regular", f"{rng.randint(1,28):02d}-10-2026", f"{tv + igst + 2*cg:.2f}",
                     "29-Karnataka", rate, f"{tv:.2f}", f"{igst:.2f}", f"{cg:.2f}", f"{cg:.2f}", "0.00", "Yes"])
    buf = io.StringIO(); csv.writer(buf).writerows(rows); data = buf.getvalue().encode()
    name, masked, key, rep = mask_file("gstr2b_oct.csv", data)
    t = masked.decode("utf-8-sig")
    leaks("gstr2b", t, list(dict.fromkeys(secrets)))
    check("gstr2b: 6 tax and value columns scaled", len(rep["scaled_columns"]) == 6, rep["scaled_columns"])
    check("gstr2b: rate column untouched", all(str(r[7]) == m[7] for r, m in zip(rows[1:], list(csv.reader(io.StringIO(t)))[1:])))
    mr = list(csv.DictReader(io.StringIO(t)))
    agg = defaultdict(D)
    for r in mr:
        agg[r["Trade/Legal name"]] += D(r["Integrated Tax(₹)"]) + D(r["Central Tax(₹)"]) + D(r["State/UT Tax(₹)"])
    ans = "| Supplier | Total ITC (₹) | Share |\n|---|---:|---:|\n" + "\n".join(
        f"| {k} | {indian(v)} | {v / sum(agg.values()) * 100:.1f}% |" for k, v in agg.items())
    back, _ = restore_pasted_text(ans, key)
    for f, v in itc.items():
        check(f"gstr2b: ITC for {f}", f"| {f} | {indian(v)} |" in back, f"want {indian(v)}")
    check("gstr2b: share % untouched", re.search(r"\| \d+\.\d% \|", back), back[:200])


# ---------------------------------------------------------------- D. board minutes as text, with DIN, CIN, crore amounts, signatures
def board_minutes():
    cin = "U72900KA2019PTC1" + str(rng.randint(10**4, 10**5 - 1))
    din1, din2 = str(rng.randint(10**7, 10**8 - 1)), str(rng.randint(10**7, 10**8 - 1))
    loan_acct = acct(15)
    text = f"""MINUTES OF THE 14TH MEETING OF THE BOARD OF DIRECTORS OF NIRMAL PHARMA PRIVATE LIMITED
CIN: {cin}
Held on 20 November 2026 at the registered office.

Present:
1. Mr. Arvind Menon, Chairman (DIN: {din1})
2. Ms. Kavya Ramesh, Director (DIN: {din2})
In attendance: CA Lakshmi Narayanan, CFO

Resolved that a term loan of Rs. 2.5 crore be availed from Axis Bank, loan account no. {loan_acct},
at 9.25% per annum, and that the CFO, Lakshmi Narayanan, be authorised to sign the documents.
The Board noted revenue of ₹14,82,35,000 for H1 FY27 against ₹11,20,00,000 last year, a growth of 32.4%.
Salary of the Managing Director was fixed at ₹48,00,000 per annum.

Regards,
Kavya Ramesh
Company Secretary
"""
    masked, key, rep = mask_pasted_text(text)
    leaks("minutes", masked, ["Arvind Menon", "Kavya Ramesh", "Lakshmi Narayanan", "Nirmal Pharma", cin, din1, din2, loan_acct,
                              "14,82,35,000", "11,20,00,000", "48,00,000", "2.5 crore"])
    check("minutes: rates and growth untouched", "9.25%" in masked and "32.4%" in masked and "14TH" in masked, masked[:400])
    back, _ = restore_pasted_text(masked, key)
    check("minutes: round trip exact", back == text, [l for l in zip(text.splitlines(), back.splitlines()) if l[0] != l[1]][:3])
    rev = re.search(r"revenue of ₹([\d,]+)", masked).group(1)
    ans, _ = restore_pasted_text(f"PERSON_001 chaired. Revenue was ₹{indian(num(rev) / 10**7, 2)} crore in H1.", key)
    check("minutes: crore answer", "₹14.82 crore" in ans, ans)


# ---------------------------------------------------------------- E. payroll Excel with UAN, ESIC, PF, Hindi name
def payroll():
    from openpyxl import Workbook, load_workbook
    wb = Workbook(); ws = wb.active; ws.title = "Nov-26"
    ws.append(["Salary register for November 2026"])
    ws.append(["Emp Code", "Name of Employee", "PAN", "UAN", "ESIC No", "Bank A/c", "Gross Salary (Rs.)", "PF Amount",
               "Professional Tax", "TDS", "Net Salary (Rs.)", "Days Paid"])
    secrets = []; net_total = D(0)
    names = NAMES[:6] + ["राहुल वर्मा"]
    for i, n in enumerate(names):
        pan = fake_pan(rng); uan = "10" + "".join(str(rng.randint(0, 9)) for _ in range(10))
        esic = "".join(str(rng.randint(0, 9)) for _ in range(10)); ac = acct(13)
        gross = D(rng.randint(25, 200) * 1000); pf = min(gross * D("0.12"), D(1800)); pt = D(200); tds = (gross * D("0.05")).quantize(D("1"))
        net = gross - pf - pt - tds; net_total += net
        ws.append([f"SS{100+i}", n, pan, uan, esic, ac, float(gross), float(pf), float(pt), float(tds), float(net), 30])
        secrets += [n, pan, uan, esic, ac]
    b = io.BytesIO(); wb.save(b)
    name, masked, key, rep = mask_file("payroll_nov.xlsx", b.getvalue())
    m = load_workbook(io.BytesIO(masked)).active
    flat = "\n".join(" ".join(str(c) for c in r if c is not None) for r in m.iter_rows(values_only=True))
    leaks("payroll", flat, secrets)
    check("payroll: days paid untouched", all(r[11] == 30 for r in m.iter_rows(min_row=3, values_only=True)))
    check("payroll: emp code kept", "SS100" in flat)
    mt = sum(D(str(r[10])) for r in m.iter_rows(min_row=3, values_only=True))
    back, _ = restore_pasted_text(f"Total net salary payable is {indian(mt)} for 7 employees.", key)
    check("payroll: total net salary", f"is {indian(net_total)} for 7 employees" in back or f"is {indian(net_total, 0)} for 7 employees" in back, (back, indian(net_total)))


# ---------------------------------------------------------------- F. email with headers and signature
def email():
    text = """From: Pooja Agarwal <pooja.agarwal@kaveriagro.example>
To: accounts@bluewave-logistics.example
Cc: Imran Sheikh <imran.s@kaveriagro.example>
Subject: Payment of invoice BWL/1123 - Rs 3,45,600

Hi team,

Please find the UTR for the NEFT of Rs 3,45,600 made today: UTR HDFCR52026112612345678.
Our GSTIN is 29AAACK7788Q1Z3 and TAN BLRK12345E. For queries call me on 9845012345.

Thanks & regards,
Pooja Agarwal
Finance Manager, Kaveri Agro Foods Pvt Ltd
+91 80 4123 4567
"""
    masked, key, rep = mask_pasted_text(text)
    leaks("email", masked, ["Pooja Agarwal", "pooja.agarwal@kaveriagro.example", "accounts@bluewave-logistics.example", "Imran Sheikh",
                            "imran.s@kaveriagro.example", "3,45,600", "HDFCR52026112612345678", "29AAACK7788Q1Z3", "BLRK12345E",
                            "9845012345", "Kaveri Agro", "4123 4567"])
    back, _ = restore_pasted_text(masked, key)
    check("email: round trip exact", back == text, [l for l in zip(text.splitlines(), back.splitlines()) if l[0] != l[1]][:3])


# ---------------------------------------------------------------- G. credit card statement PDF
def card_pdf():
    from reportlab.pdfgen import canvas
    card = luhn_card()
    path = os.path.join(tempfile.mkdtemp(), "card.pdf"); c = canvas.Canvas(path); y = 790
    lines = [f"Card statement for SUNITA DEVI", f"Card number: {card}", "Statement date: 15-Nov-2026",
             "Total amount due: Rs. 42,318.50   Minimum due: Rs. 2,120.00",
             "12-Nov  AMAZON PAY INDIA        Rs. 3,499.00", "13-Nov  SWIGGY BANGALORE        Rs. 612.50",
             f"Registered mobile: 98{rng.randint(10**7, 10**8 - 1)}"]
    for l in lines:
        c.drawString(50, y, l); y -= 18
    c.save()
    name, masked, key, _ = mask_file("card.pdf", open(path, "rb").read())
    t = masked.decode()
    leaks("card-pdf", t, ["SUNITA DEVI", card, "42,318.50", "2,120.00", "3,499.00", lines[-1].split(": ")[1]])
    check("card-pdf: merchant names kept", "AMAZON PAY" in t and "SWIGGY" in t, t)
    due = re.search(r"Total amount due: Rs\. ([\d,.]+)", t).group(1)
    back, _ = restore_pasted_text(f"PERSON_001 owes a total amount due of {due}.", key)
    check("card-pdf: total due restored", "42,318.50" in back, back)


# ---------------------------------------------------------------- H. vendor ledger CSV with quotes, multi-line cells and messy spacing
def messy_ledger():
    rows = [["Ledger: Sundry Creditors", "", "", ""], ["Party Name ", " Particulars", " Debit ", "Credit "]]
    secrets = []; credit = defaultdict(D)
    for i in range(20):
        f = rng.choice(FIRMS + NAMES[5:]); g = fake_gstin(rng); secrets += [f, g]
        amt = D(rng.randint(1000, 99999)); cr = rng.random() < 0.7
        if cr: credit[f] += amt
        part = f"Purchase bill {rng.randint(100,999)}\nGSTIN {g}\n\"urgent\"" if i % 3 == 0 else f"  Payment ref {rng.randint(1000,9999)}  "
        rows.append([f"  {f}  ", part, "" if cr else f"  {indian(amt)} ", f" {indian(amt)}  " if cr else ""])
    buf = io.StringIO(); csv.writer(buf).writerows(rows); data = buf.getvalue().encode()
    name, masked, key, rep = mask_file("ledger.csv", data)
    t = masked.decode("utf-8-sig")
    leaks("ledger", t, list(dict.fromkeys(secrets)))
    mr = list(csv.reader(io.StringIO(t)))
    agg = defaultdict(D)
    for r in mr[2:]:
        if r[3].strip(): agg[r[0].strip()] += num(r[3])
    out = io.StringIO(); w = csv.writer(out); w.writerow(["Party", "Total credit"])
    for k, v in agg.items(): w.writerow([k, f"{v:.4f}"])
    _, rest, _ = restore_file("answer.csv", out.getvalue().encode(), key)
    got = {r["Party"]: D(r["Total credit"].replace(",", "")) for r in csv.DictReader(io.StringIO(rest.decode("utf-8-sig")))}
    for f, v in credit.items():
        check(f"ledger: credit total for {f}", got.get(f) == v, (got.get(f), v))
    _, back, _ = restore_file(name, masked, key)
    check("ledger: file round trip exact", back.decode("utf-8-sig").replace("\r\n", "\n") == data.decode().replace("\r\n", "\n"), "differs")


SCENARIOS = [("bank-xlsx", bank_xlsx), ("invoice", invoice_docx), ("gstr2b", gstr2b), ("minutes", board_minutes),
             ("payroll", payroll), ("email", email), ("card-pdf", card_pdf), ("ledger", messy_ledger)]

def test_backtest_hard():
    import pytest
    pytest.importorskip("docx"); pytest.importorskip("pdfplumber"); pytest.importorskip("reportlab")
    RESULTS.clear()
    for n, fn in SCENARIOS:
        run(n, fn)
    fails = [f"{n}: {str(d)[:200]}" for n, ok, d in RESULTS if not ok]
    assert not fails, "\n".join(fails)


if __name__ == "__main__":
    for n, fn in SCENARIOS:
        run(n, fn)
    fails = [r for r in RESULTS if not r[1]]
    print(f"{len(RESULTS) - len(fails)} passed, {len(fails)} failed")
    for n, _, d in fails:
        print("FAIL", n, "|", str(d)[:300].replace("\n", " ⏎ "))
