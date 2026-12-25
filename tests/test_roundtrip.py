"""Round-trip tests on invented data: mask, let a pretend AI calculate on the masked file, restore."""

import csv
import io
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from parda import detect  # noqa: E402
from parda.files import mask_file, mask_pasted_text, restore_file, restore_pasted_text  # noqa: E402
from make_fake_data import fake_aadhaar, fake_gstin, payroll_xlsx, vendor_ledger  # noqa: E402

import random  # noqa: E402

MONEY = ["Taxable Value", "GST Amount", "TDS Amount", "Net Payable"]


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PARDA_HOME", str(tmp_path / "home"))


def rows_of(data: bytes):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def ledger(tmp_path):
    p = tmp_path / "ledger.csv"
    vendors = vendor_ledger(p)
    return p, vendors


def test_checksums_on_generated_ids():
    rng = random.Random(1)
    for _ in range(200):
        assert detect.gstin_ok(fake_gstin(rng))
        assert detect.aadhaar_valid(fake_aadhaar(rng))


def test_no_identifier_survives_masking(tmp_path):
    p, vendors = ledger(tmp_path)
    _, masked, _, report = mask_file(p.name, p.read_bytes())
    text = masked.decode("utf-8-sig")
    for v in vendors:
        for field in ("name", "pan", "gstin", "acct", "ifsc", "email", "phone"):
            assert v[field] not in text, f"{field} leaked: {v[field]}"
    assert sorted(report["scaled_columns"]) == sorted(MONEY)


def test_masked_file_restores_to_the_original(tmp_path):
    p, _ = ledger(tmp_path)
    original = rows_of(p.read_bytes())
    name, masked, key, _ = mask_file(p.name, p.read_bytes())
    _, restored, report = restore_file(name, masked, key)
    back = rows_of(restored)
    assert len(back) == len(original)
    for a, b in zip(original, back):
        for col in a:
            if col in MONEY:
                assert Decimal(a[col]) == Decimal(b[col].replace(",", "")), col
            elif col == "Narration":
                assert a[col].replace(",", "") == b[col].replace(",", "")
            else:
                assert a[col] == b[col], col
    assert not report["unknown_tokens"]


def test_ratios_hold_in_the_masked_file(tmp_path):
    p, _ = ledger(tmp_path)
    _, masked, _, _ = mask_file(p.name, p.read_bytes())
    for r in rows_of(masked):
        rate = Decimal(r["GST Rate %"])
        gst, taxable = Decimal(r["GST Amount"]), Decimal(r["Taxable Value"])
        assert abs(gst / taxable * 100 - rate) < Decimal("0.01")


def test_answer_calculated_on_masked_numbers_comes_back_right(tmp_path):
    """A pretend AI totals net payable per vendor from the masked file; restoring must give real totals."""
    p, _ = ledger(tmp_path)
    truth = defaultdict(Decimal)
    for r in rows_of(p.read_bytes()):
        truth[r["Vendor Name"]] += Decimal(r["Net Payable"])

    name, masked, key, _ = mask_file(p.name, p.read_bytes())
    masked_totals = defaultdict(Decimal)
    for r in rows_of(masked):
        masked_totals[r["Vendor Name"]] += Decimal(r["Net Payable"])

    # 1) the answer as chat text, amounts written with ₹, rounded to 2 decimals like a chatbot would
    lines = [f"- {tok}: total net payable ₹{tot:,.2f} (about 18% of it is GST)" for tok, tot in masked_totals.items()]
    answer = "Here is the summary:\n" + "\n".join(lines)
    restored, report = restore_pasted_text(answer, key)
    for vendor, total in truth.items():
        assert f"{vendor}: total net payable ₹{total:,.2f}" in restored, vendor
    assert "18%" in restored
    assert not report["unknown_tokens"]

    # 2) the answer as a CSV file
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Vendor Name", "Total Net Payable"])
    for tok, tot in masked_totals.items():
        w.writerow([tok, f"{tot:.4f}"])
    _, restored_csv, _ = restore_file("answer.csv", buf.getvalue().encode(), key)
    for r in rows_of(restored_csv):
        assert Decimal(r["Total Net Payable"]) == truth[r["Vendor Name"]].quantize(Decimal("0.01"))


def test_excel_keeps_formulas_and_restores(tmp_path):
    from openpyxl import load_workbook
    p = tmp_path / "payroll.xlsx"
    payroll_xlsx(p)
    before = load_workbook(p).active
    name, masked, key, report = mask_file(p.name, p.read_bytes())
    ws = load_workbook(io.BytesIO(masked)).active
    assert ws["G2"].value == "=E2+F2" and ws["I12"].value == "=SUM(I2:I11)"
    assert str(ws["A2"].value).startswith("PERSON_")
    assert str(ws["C2"].value).startswith("AADHAAR_") and str(ws["D2"].value).startswith("ACCT_")
    assert ws["E2"].value != before["E2"].value
    _, restored, _ = restore_file(name, masked, key)
    back = load_workbook(io.BytesIO(restored)).active
    for row in range(2, 12):
        for col in "ABCDEFH":
            assert str(back[f"{col}{row}"].value) == str(before[f"{col}{row}"].value) or \
                Decimal(str(back[f"{col}{row}"].value)) == Decimal(str(before[f"{col}{row}"].value))


def test_free_text_round_trip():
    text = ("Paid Rs. 25,000 to Mr. Kabir Mehra (PAN ABCPK1234F) on 3 Nov. "
            "Reach him at kabir.m@example.com or +91 98765 43210. GST is 18%.")
    masked, key, report = mask_pasted_text(text)
    for secret in ("Kabir Mehra", "ABCPK1234F", "kabir.m@example.com", "98765 43210", "25,000"):
        assert secret not in masked
    assert "18%" in masked
    restored, _ = restore_pasted_text(masked, key)
    assert restored == text


def test_factor_is_not_a_whole_number(tmp_path):
    p, _ = ledger(tmp_path)
    _, _, key, _ = mask_file(p.name, p.read_bytes())
    assert key.factor != key.factor.to_integral_value()


def test_word_file_round_trip():
    docx = pytest.importorskip("docx")
    d = docx.Document()
    line = ("Invoice from M/s Bluepeak Traders, GSTIN 07BHBCR3181J1ZW, amount Rs. 1,18,000/- "
            "payable to A/c 81948219935, IFSC HDFC0574351.")
    d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    name, masked, key, _ = mask_file("letter.docx", buf.getvalue())
    text = docx.Document(io.BytesIO(masked)).paragraphs[0].text
    for secret in ("Bluepeak", "07BHBCR3181J1ZW", "1,18,000", "81948219935", "HDFC0574351"):
        assert secret not in text
    _, back, _ = restore_file(name, masked, key)
    assert docx.Document(io.BytesIO(back)).paragraphs[0].text == line


def test_text_pdf_becomes_masked_text(tmp_path):
    pytest.importorskip("pdfplumber")
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    p = tmp_path / "statement.pdf"
    c = canvas.Canvas(str(p))
    c.drawString(72, 750, "Statement for Shri Rohan Saxena, PAN ABCPS1234K")
    c.drawString(72, 730, "UPI to rohan.s@okaxis Rs. 2,500.00")
    c.save()
    name, masked, key, _ = mask_file(p.name, p.read_bytes())
    text = masked.decode()
    assert name == "statement.masked.txt"
    for secret in ("Rohan Saxena", "ABCPS1234K", "rohan.s@okaxis", "2,500.00"):
        assert secret not in text
