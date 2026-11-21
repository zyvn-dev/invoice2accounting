# backend/core/ledger.py
# Day 12: persistent general ledger in SQLite.
# Money is stored as INTEGER PAISA (Rs 1.00 = 100) so arithmetic is always exact.

import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from backend.core.chart_of_accounts import load_accounts, get_account_by_code
from backend.core.journal_validator import validate_journal_entry
from backend.core.validators import has_errors

DB_PATH = str(Path(__file__).resolve().parents[2] / "data" / "ledger.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS journal_entries (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date        TEXT    NOT NULL,
    description       TEXT    NOT NULL,
    reference         TEXT    NOT NULL,
    total_paisa       INTEGER NOT NULL CHECK (total_paisa > 0),
    reverses_entry_id INTEGER REFERENCES journal_entries(id),
    posted_at         TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_lines (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id      INTEGER NOT NULL REFERENCES journal_entries(id),
    account_code  TEXT    NOT NULL,
    account_name  TEXT    NOT NULL,
    debit_paisa   INTEGER NOT NULL DEFAULT 0 CHECK (debit_paisa  >= 0),
    credit_paisa  INTEGER NOT NULL DEFAULT 0 CHECK (credit_paisa >= 0),
    CHECK ((debit_paisa > 0) <> (credit_paisa > 0))      -- exactly one side per line
);
-- An entry can be reversed at most once (enforced by the database itself):
CREATE UNIQUE INDEX IF NOT EXISTS one_reversal_per_entry
    ON journal_entries(reverses_entry_id) WHERE reverses_entry_id IS NOT NULL;
-- Posted data is immutable: any UPDATE or DELETE is rejected.
CREATE TRIGGER IF NOT EXISTS entries_no_update BEFORE UPDATE ON journal_entries
BEGIN SELECT RAISE(ABORT, 'Posted entries are immutable'); END;
CREATE TRIGGER IF NOT EXISTS entries_no_delete BEFORE DELETE ON journal_entries
BEGIN SELECT RAISE(ABORT, 'Posted entries are immutable'); END;
CREATE TRIGGER IF NOT EXISTS lines_no_update BEFORE UPDATE ON journal_lines
BEGIN SELECT RAISE(ABORT, 'Posted entries are immutable'); END;
CREATE TRIGGER IF NOT EXISTS lines_no_delete BEFORE DELETE ON journal_lines
BEGIN SELECT RAISE(ABORT, 'Posted entries are immutable'); END;
"""

class DuplicateEntryError(ValueError):
    """Raised when an entry looks like one that is already posted."""

def to_paisa(x) -> int:
    d = Decimal(str(x)) * 100
    if d != d.to_integral_value():                 # refuse 3+ decimals instead of silently rounding
        raise ValueError(f"{x} has more than 2 decimal places.")
    return int(d)

def from_paisa(p: int) -> Decimal:
    return (Decimal(p) / 100).quantize(Decimal("0.01"))

def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)                # use ":memory:" for tests
    conn.row_factory = sqlite3.Row                 # rows readable by column name
    conn.execute("PRAGMA foreign_keys = ON")       # SQLite ignores foreign keys unless asked
    conn.executescript(SCHEMA)
    return conn

def _find_duplicate(conn, entry: dict, total_paisa: int) -> int | None:
    row = conn.execute("""
        SELECT e.id FROM journal_entries e
        WHERE e.reverses_entry_id IS NULL
          AND e.entry_date = ? AND e.description = ? AND e.total_paisa = ?
          AND NOT EXISTS (SELECT 1 FROM journal_entries r WHERE r.reverses_entry_id = e.id)
        LIMIT 1""", (entry["date"], entry["description"], total_paisa)).fetchone()
    return row["id"] if row else None              # reversed originals don't count as duplicates

def post_to_ledger(conn, entry: dict, accounts: list[dict] | None = None,
                   allow_duplicate: bool = False, reverses_entry_id: int | None = None) -> int:
    accounts = accounts or load_accounts()

    issues = validate_journal_entry(entry, accounts)           # THE GATE: re-check at posting time
    if has_errors(issues):
        reasons = "; ".join(i["message"] for i in issues if i["severity"] == "error")
        raise ValueError(f"Entry failed validation and cannot be posted: {reasons}")

    lines = [(l["account_code"], l["account_name"], to_paisa(l["debit"]), to_paisa(l["credit"]))
             for l in entry["lines"]]
    total = sum(l[2] for l in lines)
    if total != sum(l[3] for l in lines):                      # belt and braces, in exact integers
        raise ValueError("Entry is unbalanced.")

    if not allow_duplicate and reverses_entry_id is None:
        dup = _find_duplicate(conn, entry, total)
        if dup is not None:
            raise DuplicateEntryError(f"This looks like entry #{dup} (same date, description and total).")

    with conn:                                                 # one transaction: all rows or none
        cur = conn.execute(
            "INSERT INTO journal_entries (entry_date, description, reference, total_paisa, reverses_entry_id, posted_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (entry["date"], entry["description"], entry["reference"], total, reverses_entry_id,
             datetime.now().isoformat(timespec="seconds")))
        entry_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO journal_lines (entry_id, account_code, account_name, debit_paisa, credit_paisa) "
            "VALUES (?, ?, ?, ?, ?)", [(entry_id, *l) for l in lines])
    return entry_id

def reverse_entry(conn, entry_id: int, on_date: str | None = None, accounts: list[dict] | None = None) -> int:
    """Corrections never edit history: post a new entry with every Dr and Cr swapped."""
    orig = conn.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
    if orig is None:
        raise ValueError(f"Entry #{entry_id} does not exist.")
    if orig["reverses_entry_id"] is not None:
        raise ValueError("A reversing entry cannot itself be reversed; post a new entry instead.")
    if conn.execute("SELECT 1 FROM journal_entries WHERE reverses_entry_id = ?", (entry_id,)).fetchone():
        raise ValueError(f"Entry #{entry_id} has already been reversed.")

    lines = conn.execute("SELECT account_code, account_name, debit_paisa, credit_paisa "
                         "FROM journal_lines WHERE entry_id = ? ORDER BY id", (entry_id,)).fetchall()
    reversal = {
        "date": on_date or date.today().isoformat(),
        "description": f"REVERSAL of entry #{entry_id}: {orig['description']}",
        "reference": orig["reference"],
        "lines": [{"account_code": l["account_code"], "account_name": l["account_name"],
                   "debit": from_paisa(l["credit_paisa"]),      # swapped sides
                   "credit": from_paisa(l["debit_paisa"])} for l in lines],
        "total_debit": from_paisa(orig["total_paisa"]), "total_credit": from_paisa(orig["total_paisa"]),
    }
    return post_to_ledger(conn, reversal, accounts, reverses_entry_id=entry_id)

def account_ledger(conn, account_code: str, accounts: list[dict] | None = None) -> dict:
    accounts = accounts or load_accounts()
    acc = get_account_by_code(accounts, account_code)
    if acc is None:
        raise ValueError(f"Unknown account {account_code}.")
    sign = 1 if acc["normal_balance"] == "Debit" else -1       # which side makes the balance grow
    rows, running = [], 0                                      # running balance in integer paisa
    for r in conn.execute("""
            SELECT e.id AS entry_id, e.entry_date, e.description, l.debit_paisa, l.credit_paisa
            FROM journal_lines l JOIN journal_entries e ON e.id = l.entry_id
            WHERE l.account_code = ?
            ORDER BY e.entry_date, e.id, l.id""", (account_code,)):
        running += sign * (r["debit_paisa"] - r["credit_paisa"])
        rows.append({"entry_id": r["entry_id"], "date": r["entry_date"], "description": r["description"],
                     "debit": from_paisa(r["debit_paisa"]), "credit": from_paisa(r["credit_paisa"]),
                     "balance": from_paisa(running)})
    return {"account": acc, "rows": rows, "closing_balance": from_paisa(running)}


if __name__ == "__main__":
    import sqlite3 as _sq
    from backend.core.extraction import mock_extract
    from backend.core.journal_engine import generate_journal_entry
    from backend.core.pending_transaction import PendingTransaction

    def make_entry(kind, code, method):
        tx = PendingTransaction.from_extraction(
            mock_extract(kind), {"has_suggestion": True, "account_code": code, "reasoning": ""})
        tx.set_payment_method(method)
        tx.confirm()
        return generate_journal_entry(tx)

    def expect(exc, fn, *args, **kw):
        try:
            fn(*args, **kw)
        except exc as e:
            return e
        raise AssertionError(f"{fn.__name__} should have raised {exc.__name__}")

    count = lambda: conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
    conn = get_connection(":memory:")                          # throwaway database, no file created

    # 1. Posting + per-account ledgers with running balances
    id1 = post_to_ledger(conn, make_entry("laptop", "1050", "credit"))
    id2 = post_to_ledger(conn, make_entry("stationery", "5000", "cash"))
    assert (id1, id2) == (1, 2)
    assert account_ledger(conn, "2000")["closing_balance"] == 177000
    assert [r["balance"] for r in account_ledger(conn, "1030")["rows"]] == [27000, 28440]
    assert account_ledger(conn, "1000")["closing_balance"] == -9440     # Cash went out: opposite side
    print("✅ posting and running balances (incl. negative = opposite side)")

    # 2. Immutability is enforced by the DATABASE
    for sql in ("UPDATE journal_lines SET debit_paisa = 1", "DELETE FROM journal_lines",
                "UPDATE journal_entries SET description = 'x'", "DELETE FROM journal_entries"):
        expect(_sq.DatabaseError, conn.execute, sql)
    print("✅ UPDATE/DELETE on posted data blocked by triggers")

    # 3. The gate: a tampered (unbalanced) entry is refused, nothing is written
    bad = make_entry("laptop", "1050", "credit")
    bad["lines"][2]["credit"] = Decimal("170000.00")
    err = expect(ValueError, post_to_ledger, conn, bad)
    assert "failed validation" in str(err) and not isinstance(err, DuplicateEntryError) and count() == 2
    print("✅ invalid entry refused at the gate")

    # 4. Duplicate guard
    expect(DuplicateEntryError, post_to_ledger, conn, make_entry("laptop", "1050", "credit"))
    assert count() == 2
    print("✅ duplicate blocked")

    # 5. Reversal: history untouched, balances cancel, only once, never a reversal of a reversal
    id3 = reverse_entry(conn, id1, on_date="2026-11-20")
    assert account_ledger(conn, "2000")["closing_balance"] == 0
    assert account_ledger(conn, "1050")["closing_balance"] == 0
    assert [r["balance"] for r in account_ledger(conn, "1030")["rows"]] == [27000, 28440, 1440]
    expect(ValueError, reverse_entry, conn, id1)
    expect(ValueError, reverse_entry, conn, id3)
    expect(ValueError, reverse_entry, conn, 99)
    print("✅ reversal cancels the original; double/nested/unknown reversals refused")

    # 6. After a reversal, re-posting a corrected entry is NOT a duplicate
    id4 = post_to_ledger(conn, make_entry("laptop", "1050", "credit"))
    assert id4 == 4
    print("✅ corrected re-post allowed after reversal")

    # 7. The fundamental invariant: the whole ledger balances
    d, c = conn.execute("SELECT SUM(debit_paisa), SUM(credit_paisa) FROM journal_lines").fetchone()
    assert d == c
    print(f"✅ whole ledger balances: Dr {from_paisa(d):,.2f} = Cr {from_paisa(c):,.2f}")