# Parda: mask PAN, GSTIN, Aadhaar and amounts before you share finance files with ChatGPT

**You want ChatGPT or Claude to help with a vendor ledger, payroll sheet or bank statement, but the file is full of PANs, GSTINs, Aadhaar numbers, bank accounts, names and real rupee figures.** Parda hides all of that on your own computer, lets the AI do the analysis on the masked copy, and then puts the real names and the real amounts back into the AI's answer.

- **No AI, no cloud.** Patterns, checksums and column headers, running locally in your browser.
- **Built for Indian finance files.** PAN, GSTIN, TAN, Aadhaar, IFSC, bank accounts, UPI IDs, Indian phone numbers, names from vendor and employee columns.
- **The maths still works.** Amounts are multiplied by a secret number, so totals, GST and TDS percentages and ratios come back exactly right.
- **Excel, CSV, text, PDF and Word.** Excel formulas are kept.

![Before and after: vendor names, GSTINs and amounts replaced by tokens and scaled numbers](docs/before-after.svg)

## How it works: four clicks

1. **Upload** your file (CSV, Excel, text, PDF with text, or Word).
2. **Download** the masked copy and give it to ChatGPT or Claude.
3. **Upload** the AI's answer (a file, or paste the text).
4. **Download** the answer with real names, IDs and rupee amounts back in.

*Every name and number in this README is invented.*

## Run it

You need Python 3.10 or newer.

```bash
pip install -r requirements.txt
python -m parda
```

Your browser opens the Parda page. On Windows you can double-click `start-parda.bat`, and on a Mac `start-parda.command`.

Command line, if you prefer:

```bash
python -m parda mask ledger.csv          # writes ledger.masked.csv
python -m parda restore answer.csv       # uses the newest key
python -m parda keys                     # lists saved keys
```

## What gets masked

| What | How it is found | Becomes |
| --- | --- | --- |
| PAN, GSTIN, TAN, IFSC | Format rules (GSTIN and PAN holder type checked) | `PAN_001`, `GSTIN_001` |
| Aadhaar | 12 digits that pass the Verhoeff checksum, or any value in an Aadhaar column | `AADHAAR_001` |
| Bank account numbers | Account columns, or digits after A/c, Acct, Account | `ACCT_001` |
| Phones, emails, UPI IDs | Indian mobile and landline formats, email and UPI patterns | `PHONE_001`, `EMAIL_001`, `UPI_001` |
| Card numbers | 13 to 19 digits that pass the Luhn check | `CARD_001` |
| CIN, DIN, UAN, ESIC, UTR, customer IDs | Company ID format, bank UTR format, or a label like DIN:, UAN, Customer ID, or a column with that name | `CIN_001`, `REF_001` |
| Amounts in words | "Rupees One Lakh … Only" | `WORDS_001` |
| People and businesses | Name columns (Vendor, Party, Employee…), titles (Mr, Shri, M/s, CA), endings (Pvt Ltd, LLP, Traders), labels (Name:, Signatory:), email From/To lines and sign-offs, NEFT/IMPS/UPI narrations | `PERSON_001`, `ORG_001` |
| Rupee amounts | Money columns (Amount, Total, GST, TDS, Salary…) and ₹ / Rs / INR in text | multiplied by a secret number |

The same value always gets the same token, so the AI can still group, count and compare.

## How the amounts work

Every amount in a file is multiplied by one secret number between 101 and 999, for example 458.302917. When the AI adds, subtracts, averages or takes a percentage, its answer is also 458.302917 times the real one, so Parda divides it back and you get the exact real figure. The number is large on purpose: even if the AI rounds a masked amount to whole rupees, the restored figure is still right to the paisa.

It is not a whole number on purpose either. With a whole number like 159, every masked amount would divide evenly by 159, and anyone could work it out.

**Where one multiplier breaks, and what Parda does about it:**

| Calculation | Still right after restoring? | What to do |
| --- | --- | --- |
| Totals, differences, averages, GST and TDS percentages, ratios, growth rates | Yes | Nothing |
| Quantity × price, where only price is a money column | Yes | Nothing |
| Rupee limits and slabs (TDS thresholds, tax slabs, GST registration limit) | No, the limit is compared with a scaled amount | Ask the AI for formulas, or check limits yourself |
| Amount × amount, squares, variance | No, they scale twice | Avoid, or restore and recompute |
| Counts, quantities, percentages, dates | Not touched | Nothing |

Parda only changes numbers it recognises as amounts: numbers with ₹, Rs or INR, numbers in money columns of a table (CSV, Excel or a markdown table in the chat), numbers right after words like "total" or "balance", and exact copies of masked amounts. Amounts in lakh, crore, k or million keep their unit. Percentages, counts and years are left alone, and anything unclear is listed so you can check. The page gives you a line to add to your prompt asking the AI to write ₹ before every amount.

## Your key file

Each masked file gets a key in `~/.parda/keys/`. It holds the real values, so:

- Keep it private, and never upload it anywhere.
- If you delete it, that masked file can't be restored.

## Limits

- It lowers the risk of sharing; it doesn't guarantee that nothing slips through. Read the masked file before you share it, and use the "check before sharing" note on the page.
- Scanned PDFs and photos aren't supported (they need OCR).
- PDFs come back as masked text, not as PDFs.
- Word files lose some formatting inside paragraphs that had changes.
- Names in free text are found only when they appear in a name column, after a title, or in a payment narration.

## Tests

```bash
pip install pytest reportlab
python -m pytest tests
```

`tests/test_backtest.py` and `tests/test_backtest_hard.py` run over 330 checks on invented bank statements (CSV and Excel, Dr/Cr columns, title rows), GST returns, tax invoices, payroll, board minutes, emails and card statements. Each check either confirms that nothing sensitive is left in the masked file, or that a pretend AI answer restores to the right real values. The tests use only invented data from `tests/make_fake_data.py`, including a round trip where a pretend AI totals the masked file and the restored totals must match the real ones to the paisa.

## Feedback

This is an early version, and feedback makes it better. [Open an issue](../../issues/new/choose) to tell us how it went, or to report something that wasn't masked. Please describe formats with made-up values, never real ones.

Ideas on the list: OCR for scanned PDFs, a browser add-on that masks text you paste into ChatGPT, and columns you can mark to keep exact.

## Licence

MIT
