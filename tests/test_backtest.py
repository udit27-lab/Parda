"""Backtest: mask varied invented files, fake the answers an AI would give, restore, and check the real values.

Run on its own (python tests/test_backtest.py) for a pass/fail list, or through pytest."""

import csv, io, os, random, re, sys, tempfile, traceback
from collections import defaultdict
from decimal import Decimal as D

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["PARDA_HOME"] = tempfile.mkdtemp()
from parda.files import mask_file, restore_file, restore_pasted_text, mask_pasted_text  # noqa
from make_fake_data import fake_pan, fake_gstin, fake_aadhaar  # noqa

rng = random.Random(2026)
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


def indian(v: D) -> str:
    s = f"{abs(v):.2f}"; i, f = s.split(".")
    if len(i) > 3:
        head, tail = i[:-3], i[-3:]; parts = []
        while len(head) > 2: parts.insert(0, head[-2:]); head = head[:-2]
        if head: parts.insert(0, head)
        i = ",".join(parts + [tail])
    return ("-" if v < 0 else "") + i + "." + f


def num(s):
    s = str(s).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").strip()
    return -D(s) if neg else D(s)


def run(name, fn):
    try:
        fn()
    except Exception as e:
        RESULTS.append((name, False, f"crashed: {type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"))


PEOPLE = ["Neha Kapoor", "Sameer Rao", "Ritika Sen", "Farhan Qureshi", "Gauri Deshpande", "Manav Tiwari"]
FIRMS = ["Indigo Loom Textiles Pvt Ltd", "Shivam Hardware Traders", "Orbit Freight LLP", "Pinecone Analytics Private Limited"]


# ---------------------------------------------------------------- 1. bank statement, ; delimiter, title rows, Dr/Cr
def bank_statement():
    rows = [["Statement of account"], ["Period: 01-Oct-2026 to 31-Oct-2026"], [],
            ["Txn Date", "Description", "Ref No", "Withdrawal (Dr)", "Deposit (Cr)", "Balance"]]
    bal = D("250000.00"); truth = defaultdict(D); payees = {}
    for i in range(40):
        who = rng.choice(PEOPLE + FIRMS)
        kind = rng.choice(["NEFT", "IMPS", "UPI"])
        amt = D(rng.randint(500, 300000)) + D(rng.randint(0, 99)) / 100
        dr = rng.random() < 0.6
        if dr:
            bal -= amt; truth[who] += amt
        else:
            bal += amt
        acct = "".join(str(rng.randint(0, 9)) for _ in range(12))
        payees[who] = acct
        desc = f"{kind}/{'TO' if dr else 'FROM'} {who}/A/c {acct}" if kind != "UPI" else f"UPI/{who.split()[0].lower()}@okhdfcbank/{who}"
        rows.append([f"{rng.randint(1,31):02d}-10-2026", desc, f"UTR{rng.randint(10**9, 10**10)}",
                     indian(amt) if dr else "", "" if dr else indian(amt), indian(bal)])
    buf = io.StringIO(); csv.writer(buf, delimiter=";").writerows(rows)
    data = buf.getvalue().encode()
    name, masked, key, rep = mask_file("hdfc_oct.csv", data)
    text = masked.decode("utf-8-sig")
    for who in PEOPLE + FIRMS:
        check(f"bank: name '{who}' hidden", who not in text and who.split()[0] not in text or who.split()[0] in ("Shivam",) and who not in text)
    for a in payees.values():
        check("bank: account hidden", a not in text, a)
    check("bank: 3 money columns scaled", len(rep["scaled_columns"]) == 3, rep["scaled_columns"])
    # AI totals withdrawals per party, from the masked file
    mrows = list(csv.reader(io.StringIO(text), delimiter=";"))
    hdr = mrows[3]
    tot = defaultdict(D)
    for r in mrows[4:]:
        if r and r[3]:
            party = re.search(r"(PERSON_\d+|ORG_\d+)", r[1])
            check("bank: narration party tokenised", party, r[1])
            if party: tot[party.group(1)] += num(r[3])
    ans = "Top payees in October:\n" + "\n".join(f"{i+1}. {t} — ₹{indian(v)}" for i, (t, v) in enumerate(sorted(tot.items(), key=lambda x: -x[1])))
    back, rr = restore_pasted_text(ans, key)
    for who, v in truth.items():
        check(f"bank: total for {who}", f"{who} — ₹{indian(v)}" in back, f"want ₹{indian(v)}")
    # markdown table answer without ₹
    md = "| Party | Total withdrawn |\n|---|---|\n" + "\n".join(f"| {t} | {indian(v)} |" for t, v in tot.items())
    back2, _ = restore_pasted_text(md, key)
    ok = all(f"| {who} | {indian(v)} |" in back2 for who, v in truth.items())
    check("bank: markdown table without ₹ restored", ok, back2[:300])
    # closing balance as untagged text with a money word
    closing = num(mrows[-1][5])
    back3, _ = restore_pasted_text(f"The closing balance is {indian(closing)} after 40 transactions.", key)
    check("bank: 'closing balance is X' without ₹ restored", indian(bal) in back3 and "40 transactions" in back3, back3)
    # round trip of file itself
    _, rest, _ = restore_file(name, masked, key)
    check("bank: file round trip exact", rest.decode("utf-8-sig").replace("\r", "") == data.decode().replace("\r", ""),
          "differs")


# ---------------------------------------------------------------- 2. messy Excel: title rows, text numbers, negatives, 2 sheets
def messy_excel():
    from openpyxl import Workbook, load_workbook
    wb = Workbook(); ws = wb.active; ws.title = "Vendors"
    ws.append(["Vendor payments FY 2026-27"]); ws.append([])
    ws.append(["S.No", "Party Name", "GSTIN", "Invoice Amount (₹)", "GST %", "TDS Deducted", "Qty", "Rate"])
    truth = []
    for i in range(15):
        firm = rng.choice(FIRMS + PEOPLE)
        amt = D(rng.randint(1000, 900000)); gst_pct = rng.choice([5, 12, 18])
        tds = (amt * D("0.02")).quantize(D("0.01"))
        as_text = i % 3 == 0
        ws.append([i + 1, firm, fake_gstin(rng), f"₹ {indian(amt)}" if as_text else float(amt), gst_pct,
                   f"({indian(tds)})" if i % 4 == 0 else float(tds), rng.randint(1, 50), rng.randint(10, 500)])
        truth.append((firm, amt, tds))
    ws.append(["", "Total", "", "=SUM(D4:D18)", "", "=SUM(F4:F18)", "", ""])
    ws2 = wb.create_sheet("Employees")
    ws2.append(["Emp ID", "Employee", "PAN", "Aadhaar No", "CTC", "Mobile"])
    emp = []
    for i in range(6):
        p, pan, ad = PEOPLE[i], fake_pan(rng), fake_aadhaar(rng)
        ws2.append([f"E{100+i}", p, pan, f"{ad[:4]} {ad[4:8]} {ad[8:]}", rng.randint(3, 30) * 100000, f"+91-9{rng.randint(10**8, 10**9-1)}"])
        emp.append((p, pan, ad))
    b = io.BytesIO(); wb.save(b); data = b.getvalue()
    name, masked, key, rep = mask_file("vendors.xlsx", data)
    m = load_workbook(io.BytesIO(masked))
    flat = " ".join(str(c.value) for s in m.worksheets for r in s.iter_rows() for c in r if c.value is not None)
    for f in FIRMS + PEOPLE:
        check(f"excel: '{f}' hidden", f not in flat)
    for p, pan, ad in emp:
        check("excel: PAN hidden", pan not in flat, pan)
        check("excel: Aadhaar hidden", ad[:4] + " " + ad[4:8] not in flat, ad)
    check("excel: formula kept", m["Vendors"]["D19"].value == "=SUM(D4:D18)")
    check("excel: Qty and Rate not scaled", "Vendors: Qty" not in rep["scaled_columns"] and "Vendors: Rate" not in rep["scaled_columns"], rep["scaled_columns"])
    check("excel: CTC scaled", "Employees: CTC" in rep["scaled_columns"], rep["scaled_columns"])
    check("excel: mobile hidden", "+91-9" not in flat)
    # AI returns a new sheet: totals per vendor, rows reordered, header renamed
    tot = defaultdict(D); tdsm = defaultdict(D)
    for r in m["Vendors"].iter_rows(min_row=4, max_row=18, values_only=True):
        tot[r[1]] += num(r[3]); tdsm[r[1]] += num(r[5])
    out = Workbook(); o = out.active; o.append(["Vendor", "Total invoice value", "Total TDS"])
    for k in sorted(tot, reverse=True):
        o.append([k, float(tot[k]), float(tdsm[k])])
    ob = io.BytesIO(); out.save(ob)
    _, rest, _ = restore_file("chatgpt_summary.xlsx", ob.getvalue(), key)
    rw = load_workbook(io.BytesIO(rest)).active
    real = defaultdict(D); realt = defaultdict(D)
    for f, a, t in truth:
        real[f] += a; realt[f] += (-t)  # parentheses rows are negative in the masked file too
    got = {r[0]: (D(str(r[1])), D(str(r[2]))) for r in rw.iter_rows(min_row=2, values_only=True)}
    for f in real:
        check(f"excel: answer total for {f}", f in got and abs(got[f][0] - real[f]) <= D("0.01"), (got.get(f), real[f]))
    # round trip of the file itself
    _, rest2, _ = restore_file(name, masked, key)
    r2 = load_workbook(io.BytesIO(rest2))
    o2 = load_workbook(io.BytesIO(data))
    same = all(str(a.value) == str(b.value) or (a.value is not None and b.value is not None and
               _close(a.value, b.value))
               for s in o2.sheetnames for ra, rb in zip(o2[s].iter_rows(), r2[s].iter_rows()) for a, b in zip(ra, rb))
    check("excel: file round trip", same)


def _close(a, b):
    try:
        return abs(num(a) - num(b)) <= D("0.01")
    except Exception:
        return False


# ---------------------------------------------------------------- 3. reworded tokens and mixed answer text
def reworded_answer():
    text = ("Reimbursement for Ms. Ritika Sen (PAN abcpr1234k) of Rs 18,450 was approved. "
            "Shri Manav Tiwari claimed ₹7,200.50. Contact: ritika.sen@example.com, 98450 12345.")
    masked, key, rep = mask_pasted_text(text)
    for s in ["Ritika Sen", "abcpr1234k", "Manav Tiwari", "18,450", "7,200.50", "ritika.sen@example.com", "98450 12345"]:
        check(f"text: '{s}' hidden", s not in masked, masked)
    toks = re.findall(r"(PERSON|PAN|EMAIL|PHONE)_(\d+)", masked)
    m = re.search(r"Rs (\S+) was", masked).group(1); m2 = re.search(r"₹(\S+?)\.\s", masked).group(1)
    total = num(m) + num(m2)
    variants = {
        "bold": f"**PERSON_001** claimed Rs {m} and **PERSON_002** claimed ₹{m2}.",
        "space": f"PERSON 001 and PERSON 002 claimed ₹{indian(total)} together.",
        "lower": f"person_001 has pan_001 on file.",
        "short": f"PERSON_1 is the bigger claim.",
        "lakh": f"Together that is about ₹{(total/100000):.4f} lakh.",
    }
    back = {k: restore_pasted_text(v, key)[0] for k, v in variants.items()}
    check("answer: bold tokens", "**Ritika Sen**" in back["bold"] and "Rs 18,450" in back["bold"] and "₹7,200.50" in back["bold"], back["bold"])
    check("answer: 'PERSON 001' with a space", "Ritika Sen and Manav Tiwari claimed ₹25,650.50" in back["space"], back["space"])
    check("answer: lowercase tokens", "Ritika Sen" in back["lower"] and "abcpr1234k".upper() in back["lower"].upper(), back["lower"])
    check("answer: PERSON_1 without zeros", "Ritika Sen" in back["short"], back["short"])
    check("answer: amount written in lakh", "₹0.2565 lakh" in back["lakh"] or "₹0.26 lakh" in back["lakh"], back["lakh"])


# ---------------------------------------------------------------- 4. percentages, counts, ratios stay untouched
def untouched_numbers():
    data = "Party,Amount\nNeha Kapoor,10000\nSameer Rao,30000\n".encode()
    name, masked, key, _ = mask_file("two.csv", data)
    rows = list(csv.reader(io.StringIO(masked.decode("utf-8-sig"))))
    a, b = num(rows[1][1]), num(rows[2][1])
    ans = (f"PERSON_002 spent ₹{indian(b)}, which is 75% of the total and 3.0 times PERSON_001. "
           f"There are 2 parties and 2 invoices from 2026. The difference is ₹{indian(b-a)} "
           f"and the average is ₹{indian((a+b)/2)}.")
    back, rep = restore_pasted_text(ans, key)
    check("numbers: share stays 75%", "75%" in back, back)
    check("numbers: ratio 3.0 untouched", "3.0 times" in back, back)
    check("numbers: counts and year untouched", "2 parties and 2 invoices from 2026" in back, back)
    check("numbers: difference right", "₹20,000" in back, back)
    check("numbers: average right", "₹20,000" in back and "average is ₹20,000" in back, back)


# ---------------------------------------------------------------- 5. Word with a table
def word_table():
    import docx
    d = docx.Document(); d.add_paragraph("Payment advice for M/s Orbit Freight LLP")
    t = d.add_table(rows=3, cols=3)
    for i, row in enumerate([["Item", "GSTIN", "Amount"], ["Freight Oct", fake_gstin(rng), "Rs. 84,500.00"], ["Freight Nov", fake_gstin(rng), "Rs. 91,250.00"]]):
        for j, v in enumerate(row):
            t.cell(i, j).text = v
    b = io.BytesIO(); d.save(b)
    name, masked, key, _ = mask_file("advice.docx", b.getvalue())
    md = docx.Document(io.BytesIO(masked))
    flat = " ".join(p.text for p in md.paragraphs) + " ".join(c.text for r in md.tables[0].rows for c in r.cells)
    check("word: firm hidden", "Orbit" not in flat, flat)
    check("word: table GSTIN hidden", "GSTIN_" in flat, flat)
    check("word: table amounts scaled", "84,500" not in flat and "91,250" not in flat, flat)
    _, back, _ = restore_file(name, masked, key)
    bd = docx.Document(io.BytesIO(back))
    check("word: round trip", bd.tables[0].cell(1, 2).text == "Rs. 84,500.00" and "Orbit Freight LLP" in bd.paragraphs[0].text,
          bd.tables[0].cell(1, 2).text)


# ---------------------------------------------------------------- 6. PDF statement
def pdf_statement():
    from reportlab.pdfgen import canvas
    path = os.path.join(tempfile.mkdtemp(), "salary_slip.pdf")
    c = canvas.Canvas(path); y = 780
    pan = fake_pan(rng)
    for line in [f"Salary slip for Gauri Deshpande  PAN: {pan}", "Bank A/c No: 501002345678  IFSC: UTIB0001234",
                 "Basic: Rs. 45,000.00   HRA: Rs. 18,000.00", "Net pay: Rs. 58,200.00"]:
        c.drawString(60, y, line); y -= 20
    c.save()
    name, masked, key, _ = mask_file("salary_slip.pdf", open(path, "rb").read())
    t = masked.decode()
    for s in ["Gauri", pan, "501002345678", "UTIB0001234", "45,000", "58,200"]:
        check(f"pdf: '{s}' hidden", s not in t, t)
    net = re.search(r"Net pay: Rs\. ([\d,.]+)", t).group(1)
    back, _ = restore_pasted_text(f"PERSON_001's net pay is ₹{net}, which is 129.33% of basic.", key)
    check("pdf: answer restored", "Gauri Deshpande's net pay is ₹58,200" in back, back)


# ---------------------------------------------------------------- 7. wrong key / unknown tokens
def wrong_key():
    _, _, key1, _ = mask_file("a.csv", b"Party,Amount\nNeha Kapoor,500\n")
    _, _, key2, _ = mask_file("b.csv", b"Party,Amount\nFarhan Qureshi,700\nSameer Rao,10\n")
    back, rep = restore_pasted_text("PERSON_002 paid ₹100.", key1)
    check("wrong key: unknown token reported", "PERSON_002" in rep["unknown_tokens"], rep)


SCENARIOS = [("bank", bank_statement), ("excel", messy_excel), ("answer", reworded_answer),
             ("numbers", untouched_numbers), ("word", word_table), ("pdf", pdf_statement), ("wrongkey", wrong_key)]


def test_backtest():
    import pytest
    pytest.importorskip("docx"); pytest.importorskip("pdfplumber"); pytest.importorskip("reportlab")
    RESULTS.clear()
    for name, fn in SCENARIOS:
        run(name, fn)
    fails = [f"{n}: {str(d)[:200]}" for n, ok, d in RESULTS if not ok]
    assert not fails, "\n".join(fails)


if __name__ == "__main__":
    for name, fn in SCENARIOS:
        run(name, fn)
    fails = [r for r in RESULTS if not r[1]]
    print(f"{len(RESULTS) - len(fails)} passed, {len(fails)} failed")
    for n, _, d in fails:
        print("FAIL", n, "|", str(d)[:400])
