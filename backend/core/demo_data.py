# backend/core/demo_data.py
# OPTIONAL dev tool: fills an EMPTY ledger with a small realistic month so the
# reports have something to show. Never touches a ledger that already has data.

from decimal import Decimal

from backend.core.chart_of_accounts import load_accounts, get_account_by_code
from backend.core.extraction import mock_extract
from backend.core.journal_engine import generate_journal_entry
from backend.core.ledger import get_connection, post_to_ledger
from backend.core.pending_transaction import PendingTransaction

def manual_entry(day: str, description: str, *lines) -> dict:
    """lines are (account_code, debit, credit) with amounts as strings like "500000.00"."""
    accounts = load_accounts()
    built = [{"account_code": code, "account_name": get_account_by_code(accounts, code)["name"],
              "debit": Decimal(dr), "credit": Decimal(cr)} for code, dr, cr in lines]
    total = sum(l["debit"] for l in built)
    return {"date": day, "description": description, "reference": "DEMO", "lines": built,
            "total_debit": total, "total_credit": total}

def invoice_entry(kind: str, account_code: str, method: str) -> dict:
    # the REAL pipeline from Days 8-9: confirmed transaction -> engine-built entry
    tx = PendingTransaction.from_extraction(
        mock_extract(kind), {"has_suggestion": True, "account_code": account_code, "reasoning": ""})
    tx.set_payment_method(method)
    tx.confirm()
    return generate_journal_entry(tx)

def seed_demo_ledger(conn) -> int:
    """Posts 5 entries and returns 5, or returns 0 if the ledger already has data."""
    if conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]:
        return 0
    entries = [
        manual_entry("2026-11-01", "Opening capital introduced by owner",
                     ("1010", "500000.00", "0.00"), ("3000", "0.00", "500000.00")),
        invoice_entry("laptop", "1050", "credit"),          # 2026-11-10: Dr 150,000 + 27,000 / Cr AP 177,000
        invoice_entry("stationery", "5000", "bank"),        # 2026-11-12: Dr 8,000 + 1,440 / Cr Bank 9,440
        manual_entry("2026-11-15", "Consulting fee received (service revenue)",
                     ("1010", "60000.00", "0.00"), ("4010", "0.00", "60000.00")),
        manual_entry("2026-11-18", "Owner drawings",
                     ("3010", "5000.00", "0.00"), ("1010", "0.00", "5000.00")),
    ]
    for e in entries:
        post_to_ledger(conn, e)          # every entry still passes the Day 10 validator at the gate
    return len(entries)

if __name__ == "__main__":
    n = seed_demo_ledger(get_connection())
    print(f"Seeded {n} demo entries." if n else
          "Ledger is not empty, nothing seeded. (Dev reset: delete data\\ledger.db)")