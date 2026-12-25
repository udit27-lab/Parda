"""Builds fake finance files for testing. Every name, ID and amount here is invented."""

import csv
import random
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from parda.detect import gstin_check_char, verhoeff_digit  # noqa: E402

FIRST = ["Aarav", "Meera", "Kabir", "Ishaan", "Tara", "Rohan", "Anaya", "Vikram", "Diya", "Arjun"]
LAST = ["Mehra", "Iyer", "Bansal", "Kulkarni", "Reddy", "Saxena", "Nair", "Chopra", "Joshi", "Pillai"]
FIRMS = ["Lotus Cloud Solutions Pvt Ltd", "Bluepeak Traders", "Saffron Desk LLP",
         "Kaveri Print Industries", "Neelgiri Data Technologies"]


def fake_pan(rng, holder="P"):
    letters = lambda n: "".join(rng.choice(string.ascii_uppercase) for _ in range(n))
    return letters(3) + holder + letters(1) + f"{rng.randint(1000, 9999)}" + letters(1)


def fake_gstin(rng, pan=None):
    state = f"{rng.choice([27, 29, 33, 7, 9]):02d}"
    first14 = state + (pan or fake_pan(rng, "C")) + "1Z"
    return first14 + gstin_check_char(first14)


def fake_aadhaar(rng):
    first11 = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return first11 + verhoeff_digit(first11)


def vendor_ledger(path: Path, rows: int = 50, seed: int = 7):
    rng = random.Random(seed)
    vendors = []
    for i in range(12):
        if i < len(FIRMS):
            name, pan = FIRMS[i], fake_pan(rng, "C")
        else:
            name, pan = f"{rng.choice(FIRST)} {rng.choice(LAST)}", fake_pan(rng, "P")
        vendors.append({
            "name": name, "pan": pan, "gstin": fake_gstin(rng, pan),
            "acct": "".join(str(rng.randint(0, 9)) for _ in range(rng.choice([11, 12, 14]))),
            "ifsc": rng.choice(["HDFC", "ICIC", "SBIN", "UTIB"]) + "0" + f"{rng.randint(0, 999999):06d}",
            "email": name.split()[0].lower() + "@example.com",
            "phone": str(rng.choice([7, 8, 9])) + "".join(str(rng.randint(0, 9)) for _ in range(9)),
        })
    header = ["Date", "Vendor Name", "PAN", "GSTIN", "Invoice No", "Taxable Value", "GST Rate %",
              "GST Amount", "TDS Amount", "Net Payable", "Bank Account No", "IFSC", "Email", "Phone",
              "Narration"]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for i in range(rows):
            v = rng.choice(vendors)
            taxable = round(rng.uniform(2_000, 4_50_000), 2)
            rate = rng.choice([5, 12, 18])
            gst = round(taxable * rate / 100, 2)
            tds = round(taxable * rng.choice([0.01, 0.02, 0.1]), 2)
            net = round(taxable + gst - tds, 2)
            w.writerow([f"2026-{rng.randint(4, 11):02d}-{rng.randint(1, 28):02d}", v["name"], v["pan"], v["gstin"],
                        f"INV-{rng.randint(1000, 9999)}", f"{taxable:.2f}", rate, f"{gst:.2f}", f"{tds:.2f}",
                        f"{net:.2f}", v["acct"], v["ifsc"], v["email"], v["phone"],
                        f"NEFT to {v['name']} A/c {v['acct']} for Rs. {net:,.2f}"])
    return vendors


def payroll_xlsx(path: Path, seed: int = 11):
    from openpyxl import Workbook
    rng = random.Random(seed)
    wb = Workbook()
    ws = wb.active
    ws.title = "Payroll Nov"
    ws.append(["Employee Name", "PAN", "Aadhaar", "Bank Account No", "Basic", "HRA", "Gross Salary",
               "TDS", "Net Pay"])
    for i in range(10):
        basic = rng.randint(20, 90) * 1000
        hra = round(basic * 0.4)
        ws.append([f"{FIRST[i]} {LAST[i]}", fake_pan(rng), fake_aadhaar(rng),
                   int("".join(str(rng.randint(1, 9)) for _ in range(12))), basic, hra, None,
                   round(basic * 0.05), None])
        r = ws.max_row
        ws[f"G{r}"] = f"=E{r}+F{r}"
        ws[f"I{r}"] = f"=G{r}-H{r}"
    ws.append(["Total", None, None, None, "=SUM(E2:E11)", "=SUM(F2:F11)", "=SUM(G2:G11)", "=SUM(H2:H11)",
               "=SUM(I2:I11)"])
    wb.save(path)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples")
    out.mkdir(parents=True, exist_ok=True)
    vendor_ledger(out / "fake_vendor_ledger.csv")
    payroll_xlsx(out / "fake_payroll.xlsx")
    print("wrote", out / "fake_vendor_ledger.csv", "and", out / "fake_payroll.xlsx")
