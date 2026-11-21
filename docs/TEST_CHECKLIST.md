| # | Scenario | Expected | Result | Notes |
|---|----------|----------|--------|-------|
| 1 | Upload a JPG, cleaning ON | Fields shown; Original/Cleaned tabs | | |
| 2 | Same JPG, cleaning OFF | Fields shown. Which is more accurate? | | |
| 3 | Upload a PDF | Fields shown; no preview | | |
| 4 | Demo mode: laptop, on credit | Dr 150,000 + 27,000 / Cr 177,000; Passed | | |
| 5 | Change Total to a wrong value, Apply | Red error; Confirm disabled; fixing re-enables it | | |
| 6 | Override the suggested account | Audit trail says "chosen by the user" | | |
| 7 | Post to ledger | Step 4; entry number; balance shown | | |
| 8 | Process the same invoice again | Duplicate warning + "Post anyway" | | |
| 9 | Reverse an entry | Account balances cancel to 0 | | |
| 10 | Reports page | Trial balance and balance sheet "Balanced" | | |
| 11 | Wrong API key in .env | Friendly error; demo mode still works | | |
| 12 | Upload a non-invoice photo | Validation errors; cannot confirm | | |