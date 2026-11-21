# backend/core/journal_validator.py
# Day 10: INDEPENDENT checker ("maker-checker"). It receives only the entry and
# the Chart of Accounts, so it never trusts whoever built the entry.
# It returns issues and NEVER edits the entry.

from datetime import datetime
from decimal import Decimal, InvalidOperation

from backend.core.chart_of_accounts import (
    load_accounts, INPUT_TAX_CODE, ROUNDING_CODE, PAYMENT_CODES)
from backend.core.validators import (                       # same issue format as Day 6
    _issue as issue, has_errors, ROUNDING_TOLERANCE, EXPECTED_TAX_RATES, RATE_TOLERANCE)

SPECIAL_CODES = {INPUT_TAX_CODE, ROUNDING_CODE} | PAYMENT_CODES   # everything except the user's chosen account

def _to_decimal(x):
    try:
        d = Decimal(str(x))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None           # rejects None, "abc", NaN, Infinity

def validate_journal_entry(entry: dict, accounts: list[dict] | None = None) -> list[dict]:
    accounts = accounts or load_accounts()
    by_code = {a["code"]: a for a in accounts}
    issues = []

    # ---- Structure ----
    lines = entry.get("lines")
    if not isinstance(lines, list) or len(lines) < 2:
        return [issue("error", "lines", "An entry needs at least two lines.")]
    try:
        datetime.strptime(str(entry.get("date", "")), "%Y-%m-%d")
    except ValueError:
        issues.append(issue("error", "date", "Date must be a valid YYYY-MM-DD date."))

    # ---- Per-line rules ----
    parsed = []                                    # (code, debit, credit) for every readable line
    for i, l in enumerate(lines):
        l = l if isinstance(l, dict) else {}
        code = str(l.get("account_code", ""))
        debit, credit = _to_decimal(l.get("debit")), _to_decimal(l.get("credit"))
        if debit is None or credit is None:
            issues.append(issue("error", f"lines.{i}", "Debit/credit is missing or not a valid number."))
            continue
        parsed.append((code, debit, credit))

        if code not in by_code:
            issues.append(issue("error", f"lines.{i}.account_code",
                                f"Account '{code}' is not in the Chart of Accounts."))
        elif l.get("account_name") != by_code[code]["name"]:
            issues.append(issue("error", f"lines.{i}.account_name",
                                f"Name does not match the Chart ('{by_code[code]['name']}')."))
        if debit < 0 or credit < 0:
            issues.append(issue("error", f"lines.{i}", "Amounts cannot be negative."))
        if (debit > 0) == (credit > 0):            # both sides, or neither side
            issues.append(issue("error", f"lines.{i}", "A line must have exactly one of debit or credit."))
        if debit.as_tuple().exponent < -2 or credit.as_tuple().exponent < -2:
            issues.append(issue("error", f"lines.{i}.amount", "Amounts may have at most 2 decimal places."))
            # also catches floats leaking in: str(0.1+0.2) = '0.30000000000000004'

    # ---- Balance and header integrity ----
    total_debit = sum((d for _, d, _ in parsed), Decimal("0"))
    total_credit = sum((c for _, _, c in parsed), Decimal("0"))
    if total_debit != total_credit:
        issues.append(issue("error", "lines",
                            f"Entry is unbalanced: debits {total_debit} != credits {total_credit}."))
    if total_debit <= 0:
        issues.append(issue("error", "lines", "Entry total must be greater than 0."))
    for key, actual in (("total_debit", total_debit), ("total_credit", total_credit)):
        if _to_decimal(entry.get(key)) != actual:  # catches a tampered or stale header
            issues.append(issue("error", key, f"Stored {key} does not match the sum of the lines."))

    # ---- Tax consistency ----
    tax = [(d, c) for code, d, c in parsed if code == INPUT_TAX_CODE]
    if len(tax) > 1:
        issues.append(issue("error", "input_tax", "More than one Input Tax line."))
    elif tax:
        tax_d, tax_c = tax[0]
        on_debit_side = tax_d > 0
        # "base" = the user's chosen account(s), on the same side as the tax line
        base = sum((d if on_debit_side else c for code, d, c in parsed
                    if code not in SPECIAL_CODES), Decimal("0"))
        if base == 0:
            issues.append(issue("error", "input_tax",
                                "Input Tax must be on the same side as the purchased account."))
        else:
            rate = float((tax_d if on_debit_side else tax_c) / base)   # float OK: plausibility check, not money
            if not any(abs(rate - r) <= RATE_TOLERANCE for r in EXPECTED_TAX_RATES):
                issues.append(issue("warning", "input_tax",
                                    f"Effective tax rate {rate:.1%} is unusual - please check."))

    # ---- Rounding account must stay small ----
    limit = Decimal(str(ROUNDING_TOLERANCE))
    for code, d, c in parsed:
        if code == ROUNDING_CODE and max(d, c) > limit:
            issues.append(issue("error", "rounding",
                                f"Rounding adjustment {max(d, c)} exceeds the Rs {limit} limit."))

    if not any(code in PAYMENT_CODES for code, _, _ in parsed):
        issues.append(issue("warning", "lines", "No Cash, Bank or Accounts Payable line - is the payment side missing?"))

    return issues


if __name__ == "__main__":
    def good_entry() -> dict:
        def line(code, name, dr, cr):
            return {"account_code": code, "account_name": name, "debit": Decimal(dr), "credit": Decimal(cr)}
        return {"date": "2026-11-10", "description": "Purchase", "reference": "INV-1",
                "lines": [line("1050", "Computer Equipment", "150000.00", "0.00"),
                          line("1030", "Input Tax",          "27000.00",  "0.00"),
                          line("2000", "Accounts Payable",   "0.00",      "177000.00")],
                "total_debit": Decimal("177000.00"), "total_credit": Decimal("177000.00")}

    assert validate_journal_entry(good_entry()) == []
    print("✅ good entry: clean")

    def big_rounding(e):      # a Rs 5 "rounding" line that hides a real difference
        e["lines"].insert(2, {"account_code": "5060", "account_name": "Rounding Adjustment",
                              "debit": Decimal("5.00"), "credit": Decimal("0.00")})
        e["lines"][3]["credit"] = Decimal("177005.00")
        e["total_debit"] = e["total_credit"] = Decimal("177005.00")

    def odd_rate(e):          # 25% tax, otherwise balanced
        e["lines"][1]["debit"] = Decimal("37500.00")
        e["lines"][2]["credit"] = Decimal("187500.00")
        e["total_debit"] = e["total_credit"] = Decimal("187500.00")

    def no_payment_line(e):   # credit goes to an expense account instead of cash/bank/payable
        e["lines"][2].update(account_code="5050", account_name="Miscellaneous Expense")

    cases = [
        ("unbalanced entry",            lambda e: e["lines"][2].update(credit=Decimal("170000.00")), "error", "lines"),
        ("unknown account 9999",        lambda e: e["lines"][0].update(account_code="9999"),         "error", "lines.0.account_code"),
        ("account name mismatch",       lambda e: e["lines"][0].update(account_name="Cash"),         "error", "lines.0.account_name"),
        ("debit AND credit on one line",lambda e: e["lines"][0].update(credit=Decimal("5.00")),      "error", "lines.0"),
        ("3 decimal places",            lambda e: e["lines"][1].update(debit=Decimal("27000.001")),  "error", "lines.1.amount"),
        ("Input Tax on wrong side",     lambda e: e["lines"][1].update(debit=Decimal("0.00"), credit=Decimal("27000.00")), "error", "input_tax"),
        ("rounding larger than Rs 1",   big_rounding,                                                "error", "rounding"),
        ("header total tampered",       lambda e: e.update(total_debit=Decimal("1.00")),             "error", "total_debit"),
        ("25% tax rate",                odd_rate,                                                    "warning", "input_tax"),
        ("no cash/bank/payable line",   no_payment_line,                                             "warning", "lines"),
    ]
    for label, mutate, severity, field in cases:
        e = good_entry()
        mutate(e)
        issues = validate_journal_entry(e)
        assert any(i["severity"] == severity and i["field"] == field for i in issues), (label, issues)
        print(f"✅ caught: {label}")