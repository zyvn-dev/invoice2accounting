# tests/test_end_to_end.py
# Day 14: INTEGRATION test. Unit tests prove each module works alone; this proves
# the modules work TOGETHER, from extracted data all the way to financial statements.
#   python -m tests.test_end_to_end                              offline, no API
#   python -m tests.test_end_to_end --live data/samples/a.jpg    real Gemini (2 API calls per file)

import sys
from pathlib import Path

from backend.core.account_suggester import suggest_account
from backend.core.demo_data import seed_demo_ledger
from backend.core.extraction import mock_extract
from backend.core.journal_engine import build_and_validate, format_entry
from backend.core.ledger import DuplicateEntryError, account_ledger, get_connection, post_to_ledger, reverse_entry
from backend.core.pending_transaction import PendingTransaction
from backend.core.reports import balance_sheet, income_statement, trial_balance
from backend.core.validators import has_errors

ROOT = Path(__file__).resolve().parents[1]

def check_books(conn, label: str) -> None:
    """The two invariants that must hold after ANY sequence of postings."""
    assert trial_balance(conn)["balanced"], f"{label}: trial balance is out of balance"
    assert balance_sheet(conn)["balanced"], f"{label}: assets != liabilities + equity"

def expect(exc, fn, *args):
    try:
        fn(*args)
    except exc:
        return
    raise AssertionError(f"{fn.__name__} should have raised {exc.__name__}")

def new_tx(extracted: dict, code: str) -> PendingTransaction:
    return PendingTransaction.from_extraction(
        extracted, {"has_suggestion": True, "account_code": code, "reasoning": "test"})

def process(conn, tx: PendingTransaction, method: str) -> int:
    """confirm -> maker builds the entry -> checker validates it -> post. Returns the entry id."""
    tx.set_payment_method(method)
    tx.confirm()
    entry, issues = build_and_validate(tx)
    assert not has_errors(issues), issues
    return post_to_ledger(conn, entry)

def stationery() -> dict:
    inv = mock_extract("stationery")
    inv.update(invoice_number="LS-9000", date="2026-11-20")   # different from the seeded one: not a duplicate
    return inv

def run_offline() -> None:
    conn = get_connection(":memory:")             # throwaway database: no file, no cleanup
    assert seed_demo_ledger(conn) == 5
    check_books(conn, "baseline")
    print("✅ baseline: demo ledger loaded, books balance")

    # 1. Normal flow: expense paid by bank
    process(conn, new_tx(stationery(), "5000"), "bank")
    assert account_ledger(conn, "1010")["closing_balance"] == 536120      # 545,560 - 9,440
    assert income_statement(conn)["net_income"] == 44000                  # 60,000 - (8,000 + 8,000)
    check_books(conn, "after bank purchase")
    print("✅ invoice -> journal -> ledger -> reports (bank purchase)")

    # 2. The AI misreads the total: the human must fix it, and may override the account
    bad = mock_extract("laptop")
    bad.update(invoice_number="INV-9001", date="2026-11-21", total=170000)   # simulated misread
    tx = new_tx(bad, "1050")
    assert any("validation error" in b for b in tx.blockers())            # confirm is blocked
    tx.edit("total", 177000)                                              # user corrects it
    assert not any("validation error" in b for b in tx.blockers())
    tx.select_account("1040")                                             # user prefers Office Equipment
    assert tx.account_source == "user" and len(tx.edit_log) == 1
    laptop_id = process(conn, tx, "credit")
    assert account_ledger(conn, "2000")["closing_balance"] == 354000      # 177,000 + 177,000
    check_books(conn, "after human correction")
    print("✅ AI error blocked -> human fixed + overrode account -> posted")

    # 3. Mistake found later: reverse, never edit
    reverse_entry(conn, laptop_id, on_date="2026-11-22")
    assert account_ledger(conn, "2000")["closing_balance"] == 177000
    assert account_ledger(conn, "1040")["closing_balance"] == 0
    check_books(conn, "after reversal")
    print("✅ reversal restored balances; history untouched")

    # 4. The same invoice cannot be posted twice
    expect(DuplicateEntryError, process, conn, new_tx(stationery(), "5000"), "bank")
    print("✅ duplicate invoice blocked")

    # 5. Final state, in exact numbers
    bs = balance_sheet(conn)
    assert (bs["total_assets"], bs["total_liabilities"], bs["total_equity"]) == (716000, 177000, 539000)
    d, c = conn.execute("SELECT SUM(debit_paisa), SUM(credit_paisa) FROM journal_lines").fetchone()
    assert d == c
    print("✅ final: assets 716,000 = liabilities 177,000 + equity 539,000 | whole ledger Dr = Cr")

def run_live(paths: list[str]) -> None:
    from preprocessing.preprocess import preprocess_image
    from backend.core.llm_extractor import extract_fields
    if not paths:
        sys.exit("Usage: python -m tests.test_end_to_end --live data/samples/a.jpg [more files]")
    conn = get_connection(":memory:")
    seed_demo_ledger(conn)                        # gives the business a bank balance to pay from
    for path in paths:
        print(f"\n=== {path} ===")
        clean = ROOT / "data" / "processed" / f"e2e_{Path(path).stem}.jpg"
        preprocess_image(path, str(clean))        # OpenCV (Day 2)
        extracted = extract_fields(str(clean))    # Gemini (Day 5) + validation (Day 6)
        suggestion = suggest_account(extracted)   # Gemini (Day 7)
        tx = PendingTransaction.from_extraction(extracted, suggestion)
        if tx.account_code is None:
            tx.select_account("5050")             # no valid suggestion: a human would choose
        tx.set_payment_method("bank")
        print(f"vendor={extracted['vendor_name']!r}  total={extracted['total']}  account={tx.account_code}")
        print("validation:", tx.issues or "clean ✅")
        if tx.blockers():
            print("⛔ blocked for human review (this is correct behaviour):", tx.blockers())
            continue
        tx.confirm()
        entry, issues = build_and_validate(tx)
        print(format_entry(entry))
        print("journal check:", issues or "clean ✅")
        if has_errors(issues):
            continue
        try:
            post_to_ledger(conn, entry)
        except DuplicateEntryError as e:
            print("⚠️", e)
            continue
        check_books(conn, path)
    print("\n✅ live pipeline finished")

if __name__ == "__main__":
    if "--live" in sys.argv:
        run_live(sys.argv[sys.argv.index("--live") + 1:])
    else:
        run_offline()