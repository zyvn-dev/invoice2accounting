# backend/core/reports.py
# Day 13: trial balance, income statement (P&L) and balance sheet.
# They are VIEWS of the ledger: every number is a SUM() over journal_lines in
# integer paisa, so a report can never disagree with the ledger. Read-only.

from backend.core.chart_of_accounts import load_accounts, get_account_by_code
from backend.core.ledger import from_paisa

def _totals_by_account(conn, date_from=None, date_to=None) -> dict:
    """{account_code: (total_debit_paisa, total_credit_paisa)} for entries inside the date range."""
    rows = conn.execute("""
        SELECT l.account_code, SUM(l.debit_paisa) AS d, SUM(l.credit_paisa) AS c
        FROM journal_lines l JOIN journal_entries e ON e.id = l.entry_id
        WHERE (? IS NULL OR e.entry_date >= ?) AND (? IS NULL OR e.entry_date <= ?)
        GROUP BY l.account_code""", (date_from, date_from, date_to, date_to)).fetchall()
    # ISO dates (YYYY-MM-DD) sort alphabetically = chronologically, so plain string comparison works.
    return {r["account_code"]: (r["d"], r["c"]) for r in rows}

def _classified(conn, accounts, date_from, date_to):
    out = []
    for code, (d, c) in sorted(_totals_by_account(conn, date_from, date_to).items()):
        acc = get_account_by_code(accounts, code)
        if acc is None:   # never skip silently: a skipped account would make the report stop balancing
            raise ValueError(f"Posted account {code} is missing from the Chart of Accounts.")
        out.append((acc, d, c))
    return out

def _row(acc: dict, paisa: int) -> dict:
    return {"code": acc["code"], "name": acc["name"], "amount": from_paisa(paisa)}

def trial_balance(conn, as_of: str | None = None, accounts: list[dict] | None = None) -> dict:
    accounts = accounts or load_accounts()
    rows, total_d, total_c = [], 0, 0
    for acc, d, c in _classified(conn, accounts, None, as_of):
        net = d - c                       # >0: debit balance, <0: credit balance
        if net == 0:
            continue                      # e.g. an account fully cancelled by a reversal
        rows.append({"code": acc["code"], "name": acc["name"], "type": acc["type"],
                     "debit": from_paisa(max(net, 0)), "credit": from_paisa(max(-net, 0))})
        total_d += max(net, 0)
        total_c += max(-net, 0)
    return {"rows": rows, "total_debit": from_paisa(total_d), "total_credit": from_paisa(total_c),
            "balanced": total_d == total_c}          # compared in exact integers

def income_statement(conn, date_from: str | None = None, date_to: str | None = None,
                     accounts: list[dict] | None = None) -> dict:
    accounts = accounts or load_accounts()
    revenue, expenses, rev_p, exp_p = [], [], 0, 0
    for acc, d, c in _classified(conn, accounts, date_from, date_to):
        if acc["type"] == "Revenue" and c - d != 0:      # revenue grows on the CREDIT side
            revenue.append(_row(acc, c - d)); rev_p += c - d
        elif acc["type"] == "Expense" and d - c != 0:    # expenses grow on the DEBIT side
            expenses.append(_row(acc, d - c)); exp_p += d - c
    return {"revenue": revenue, "expenses": expenses, "total_revenue": from_paisa(rev_p),
            "total_expenses": from_paisa(exp_p), "net_income": from_paisa(rev_p - exp_p)}

def balance_sheet(conn, as_of: str | None = None, accounts: list[dict] | None = None) -> dict:
    accounts = accounts or load_accounts()
    assets, liabilities, equity, warnings = [], [], [], []
    a_p = l_p = e_p = earn_p = 0
    for acc, d, c in _classified(conn, accounts, None, as_of):
        kind = acc["type"]
        if kind == "Asset":
            amt, target = d - c, assets; a_p += amt
        elif kind == "Liability":
            amt, target = c - d, liabilities; l_p += amt
        elif kind == "Equity":
            amt, target = c - d, equity; e_p += amt      # Owner's Drawings (debit-normal) comes out NEGATIVE
        elif kind == "Revenue":
            earn_p += c - d; continue                    # profit flows into equity, no section of its own
        elif kind == "Expense":
            earn_p -= d - c; continue
        else:
            raise ValueError(f"Unknown account type '{kind}' for {acc['code']}.")
        if amt != 0:
            target.append(_row(acc, amt))
        if kind in ("Asset", "Liability") and amt < 0:
            warnings.append({"severity": "warning", "field": acc["code"],
                             "message": f"{acc['name']} has a negative balance ({from_paisa(amt):,.2f}): it sits on "
                                        "its opposite side. Check for a missing opening balance or a wrongly entered payment."})
    return {"assets": assets, "liabilities": liabilities, "equity": equity,
            "earnings": from_paisa(earn_p),                         # accumulated net profit to date
            "total_assets": from_paisa(a_p), "total_liabilities": from_paisa(l_p),
            "total_equity": from_paisa(e_p + earn_p),               # capital - drawings + earnings
            "balanced": a_p == l_p + e_p + earn_p,                  # the accounting equation, in exact integers
            "warnings": warnings}


if __name__ == "__main__":
    from decimal import Decimal
    from backend.core.demo_data import seed_demo_ledger, invoice_entry
    from backend.core.ledger import get_connection, post_to_ledger, reverse_entry

    conn = get_connection(":memory:")
    assert seed_demo_ledger(conn) == 5
    assert seed_demo_ledger(conn) == 0                                  # refuses to seed twice

    # 1. Trial balance (hand-calculated: Bank 545,560 + Input Tax 28,440 + Equipment 150,000 + Drawings 5,000 + Supplies 8,000)
    tb = trial_balance(conn)
    by = {r["code"]: r for r in tb["rows"]}
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"] == 737000
    assert by["1010"]["debit"] == 545560 and by["2000"]["credit"] == 177000 and by["3010"]["debit"] == 5000
    print("✅ trial balance balances: Dr 737,000.00 = Cr 737,000.00")

    # 2. Profit & loss (laptop is an ASSET, so it is NOT in expenses; Input Tax is not an expense either)
    pl = income_statement(conn)
    assert (pl["total_revenue"], pl["total_expenses"], pl["net_income"]) == (60000, 8000, 52000)
    assert income_statement(conn, "2026-11-12", "2026-11-30")["net_income"] == 52000
    quiet = income_statement(conn, date_to="2026-11-11")                # before the supplies and the income
    assert quiet["net_income"] == 0 and quiet["revenue"] == [] and quiet["expenses"] == []
    print("✅ P&L: revenue 60,000 - expenses 8,000 = net profit 52,000 (date filters work)")

    # 3. Balance sheet: A = L + E, drawings reduce equity, profit flows in from the P&L
    bs = balance_sheet(conn)
    eq = {r["code"]: r["amount"] for r in bs["equity"]}
    assert bs["total_assets"] == 724000 and bs["total_liabilities"] == 177000 and bs["total_equity"] == 547000
    assert bs["balanced"] and bs["warnings"] == []
    assert eq["3000"] == 500000 and eq["3010"] == -5000 and bs["earnings"] == 52000
    assert balance_sheet(conn, "2026-11-10")["total_assets"] == 677000 and balance_sheet(conn, "2026-11-10")["balanced"]
    print("✅ balance sheet: Assets 724,000 = Liabilities 177,000 + Equity 547,000 (also as of 10 Nov)")

    # 4. A reversal keeps everything consistent (laptop purchase reversed; entry #2)
    reverse_entry(conn, 2, on_date="2026-11-20")
    tb, bs = trial_balance(conn), balance_sheet(conn)
    assert tb["balanced"] and "2000" not in {r["code"] for r in tb["rows"]}     # payable fully cancelled
    assert bs["balanced"] and bs["total_assets"] == 547000 and income_statement(conn)["net_income"] == 52000
    print("✅ after a reversal: still balanced, P&L unchanged, assets 547,000")

    # 5. Negative cash (no opening balance) is flagged, yet the sheet still balances
    conn2 = get_connection(":memory:")
    post_to_ledger(conn2, invoice_entry("stationery", "5000", "cash"))
    bs2 = balance_sheet(conn2)
    assert bs2["balanced"] and any(w["field"] == "1000" for w in bs2["warnings"])
    print("✅ negative cash triggers a warning")