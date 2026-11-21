# backend/core/journal_engine.py
# Day 9: confirmed transaction -> balanced double-entry journal entry. Rules only, no LLM.

from decimal import Decimal, ROUND_HALF_UP    # Decimal = exact decimal arithmetic (floats are not)

from backend.core.chart_of_accounts import load_accounts, get_account_by_code, INPUT_TAX_CODE, ROUNDING_CODE
from backend.core.journal_validator import validate_journal_entry
from backend.core.extraction import InvoiceData, mock_extract
from backend.core.pending_transaction import PendingTransaction, CONFIRMED
from backend.core.validators import ROUNDING_TOLERANCE

PAYMENT_ACCOUNT = {"cash": "1000", "bank": "1010", "credit": "2000"}   # which account gets the CREDIT

def money(x) -> Decimal:
    # str() first: Decimal(9.06) would copy the float's binary error; Decimal("9.06") is exact.
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def _line(accounts, code, debit=Decimal("0.00"), credit=Decimal("0.00")) -> dict:
    acc = get_account_by_code(accounts, code)
    if acc is None:                            # never invent or guess an account
        raise ValueError(f"Account {code} is missing from the Chart of Accounts.")
    return {"account_code": code, "account_name": acc["name"], "debit": debit, "credit": credit}

def generate_journal_entry(tx: PendingTransaction, accounts: list[dict] | None = None) -> dict:
    if tx.status != CONFIRMED:
        raise ValueError("Journal entries are generated only from confirmed transactions.")
    accounts = accounts or load_accounts()
    inv = InvoiceData.model_validate(tx.invoice)   # re-parse: guarantees real numbers (see review note 2)

    subtotal, tax, total = money(inv.subtotal), money(inv.tax_amount), money(inv.total)
    diff = total - (subtotal + tax)                # >0: invoice total is HIGHER than subtotal + tax
    if abs(diff) > money(ROUNDING_TOLERANCE):      # same Rs 1 limit as the validator
        raise ValueError(f"Subtotal + tax differs from total by {diff}. Fix the invoice before posting.")

    lines = [_line(accounts, tx.account_code, debit=subtotal)]          # Dr the confirmed account
    if tax > 0:
        lines.append(_line(accounts, INPUT_TAX_CODE, debit=tax))        # Dr Input Tax
    if diff > 0:                                                        # debits are short -> Dr rounding
        lines.append(_line(accounts, ROUNDING_CODE, debit=diff))
    elif diff < 0:                                                      # debits are over -> Cr rounding
        lines.append(_line(accounts, ROUNDING_CODE, credit=-diff))
    lines.append(_line(accounts, PAYMENT_ACCOUNT[tx.payment_method], credit=total))  # Cr cash/bank/payable

    total_debit = sum(l["debit"] for l in lines)
    total_credit = sum(l["credit"] for l in lines)
    if total_debit != total_credit:                # internal safety net; Day 10 adds the independent validator
        raise RuntimeError(f"Internal error: entry unbalanced ({total_debit} vs {total_credit}).")

    return {
        "date": inv.date,
        "description": f"Purchase from {inv.vendor_name} - Invoice {inv.invoice_number}",
        "reference": inv.invoice_number,
        "lines": lines,
        "total_debit": total_debit,
        "total_credit": total_credit,
    }

def build_and_validate(tx: PendingTransaction, accounts: list[dict] | None = None) -> tuple[dict, list[dict]]:
    """Maker builds, checker audits. Day 11's UI shows `issues` and blocks posting on any error."""
    accounts = accounts or load_accounts()
    entry = generate_journal_entry(tx, accounts)
    return entry, validate_journal_entry(entry, accounts)

def format_entry(e: dict) -> str:
    rows = [f'{e["date"]}  {e["description"]}']
    for l in e["lines"]:
        dr = f'{l["debit"]:>13,.2f}' if l["debit"] else " " * 13
        cr = f'{l["credit"]:>13,.2f}' if l["credit"] else " " * 13
        rows.append(f'  {l["account_code"]} {l["account_name"]:<32}{dr}{cr}')
    rows.append(f'  {"TOTAL":<33}{e["total_debit"]:>13,.2f}{e["total_credit"]:>13,.2f}')
    return "\n".join(rows)


if __name__ == "__main__":
    D = Decimal

    def confirmed(extracted, code, method):
        tx = PendingTransaction.from_extraction(
            extracted, {"has_suggestion": True, "account_code": code, "reasoning": ""})
        tx.set_payment_method(method)
        tx.confirm()
        return tx

    def lines_of(entry):
        return [(l["account_code"], l["debit"], l["credit"]) for l in entry["lines"]]

    def expect_error(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return
        raise AssertionError("should have raised ValueError")

    def rounded_invoice(total):                    # subtotal + tax = 1456.71, printed total differs
        inv = mock_extract("laptop")
        inv["line_items"] = [{"description": "Laptop", "quantity": 1, "unit_price": 1234.50, "amount": 1234.50}]
        inv.update(subtotal=1234.50, tax_amount=222.21, total=total)
        return inv

    # 1. The proposal's own example: laptop bought ON CREDIT
    e = generate_journal_entry(confirmed(mock_extract("laptop"), "1050", "credit"))
    assert lines_of(e) == [("1050", 150000, 0), ("1030", 27000, 0), ("2000", 0, 177000)]
    print(format_entry(e)); print("✅ laptop on credit\n")

    # 2. Same logic, different payment method
    e = generate_journal_entry(confirmed(mock_extract("stationery"), "5000", "cash"))
    assert lines_of(e) == [("5000", 8000, 0), ("1030", 1440, 0), ("1000", 0, 9440)]
    print("✅ stationery paid in cash")

    # 3. No tax -> no Input Tax line (the Day 5 sample: Rs 80, bank)
    inv = {"vendor_name": "Fahad Bashir", "invoice_number": "933421-1", "date": "2015-10-22",
           "line_items": [{"description": "4113 patent records", "quantity": 1, "unit_price": 80, "amount": 80}],
           "subtotal": 80, "tax_amount": 0, "total": 80}
    e = generate_journal_entry(confirmed(inv, "5050", "bank"))
    assert lines_of(e) == [("5050", 80, 0), ("1010", 0, 80)]
    print("✅ zero tax: no Input Tax line")

    # 4. Rounding in BOTH directions; still balanced
    e = generate_journal_entry(confirmed(rounded_invoice(1457), "1050", "credit"))
    assert lines_of(e)[2] == ("5060", D("0.29"), 0) and e["total_debit"] == e["total_credit"]
    e = generate_journal_entry(confirmed(rounded_invoice(1456), "1050", "cash"))
    assert lines_of(e)[2] == ("5060", 0, D("0.71")) and e["total_debit"] == e["total_credit"]
    print("✅ rounding adjustment (debit and credit side)")

    # 5. Guards: unconfirmed refused; tampered data refused
    expect_error(generate_journal_entry,
                 PendingTransaction.from_extraction(mock_extract("laptop"), {"has_suggestion": False}))
    tx = confirmed(mock_extract("laptop"), "1050", "credit")
    tx.invoice["total"] = 999999                   # bypasses edit() on purpose: simulates corruption
    expect_error(generate_journal_entry, tx)
    print("✅ guards: unconfirmed and tampered data refused")

    # 6. Independent check: everything the engine produces must pass the validator
    for label, inv, code, method in [
        ("laptop/credit",    mock_extract("laptop"),     "1050", "credit"),
        ("stationery/cash",  mock_extract("stationery"), "5000", "cash"),
        ("rounding +0.29",   rounded_invoice(1457),      "1050", "credit"),
        ("rounding -0.71",   rounded_invoice(1456),      "1050", "cash"),
    ]:
        entry, issues = build_and_validate(confirmed(inv, code, method))
        assert issues == [], (label, issues)
    print("✅ engine output passes independent validation")