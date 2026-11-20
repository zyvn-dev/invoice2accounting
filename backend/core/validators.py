# backend/core/validators.py
# Day 6: checks extracted invoice data. Returns a LIST OF ISSUES; never edits
# the data (rule: flag for the user, never silently correct).
# Day 10 will add validate_journal_entry() to this same file.

from datetime import datetime
from pydantic import ValidationError
from backend.core.extraction import InvoiceData, mock_extract

ROUNDING_TOLERANCE = 1.0                       # rupees: invoices often round to the nearest rupee
EXPECTED_TAX_RATES = [0.0, 0.13, 0.15, 0.16, 0.18]   # ASSUMPTION: goods 18%, services ~13-16%, or none
RATE_TOLERANCE = 0.01                          # 1 percentage point of slack

def _issue(severity: str, field: str, message: str) -> dict:
    return {"severity": severity, "field": field, "message": message}

def has_errors(issues: list[dict]) -> bool:
    return any(i["severity"] == "error" for i in issues)   # errors block; warnings don't

def validate_extracted_fields(data: dict) -> list[dict]:
    issues = []

    # ---- Layer 1: shape and types ----
    try:
        inv = InvoiceData.model_validate(data)   # raises if a key is missing or a type is wrong
    except ValidationError as e:
        for err in e.errors():                   # each err has 'loc' (path) and 'msg'
            issues.append(_issue("error", ".".join(map(str, err["loc"])), err["msg"]))
        return issues                            # can't check business rules on malformed data

    # ---- Layer 2: accounting-sense rules ----
    try:
        if datetime.strptime(inv.date, "%Y-%m-%d") > datetime.now():
            issues.append(_issue("warning", "date", "Date is in the future - check for a misread digit."))
    except ValueError:
        issues.append(_issue("error", "date", f"'{inv.date}' is not a valid YYYY-MM-DD date."))

    if not inv.line_items:
        issues.append(_issue("error", "line_items", "No line items found."))
    for i, li in enumerate(inv.line_items):
        if li.quantity <= 0:
            issues.append(_issue("error", f"line_items.{i}.quantity", "Quantity must be greater than 0."))
        if li.unit_price < 0 or li.amount < 0:
            issues.append(_issue("error", f"line_items.{i}.amount", "Amounts cannot be negative."))
        if abs(li.quantity * li.unit_price - li.amount) > ROUNDING_TOLERANCE:
            issues.append(_issue("warning", f"line_items.{i}.amount",
                                 "quantity x unit price does not match amount (discount?)."))

    if inv.subtotal <= 0:
        issues.append(_issue("error", "subtotal", "Subtotal must be greater than 0."))
    if inv.tax_amount < 0:
        issues.append(_issue("error", "tax_amount", "Tax cannot be negative."))
    if inv.total <= 0:
        issues.append(_issue("error", "total", "Total must be greater than 0."))

    # The key rule: Dr subtotal + Dr tax = Cr total must be able to balance (Day 9).
    if abs(inv.subtotal + inv.tax_amount - inv.total) > ROUNDING_TOLERANCE:
        issues.append(_issue("error", "total",
                             f"Subtotal {inv.subtotal} + tax {inv.tax_amount} != total {inv.total}."))

    items_sum = sum(li.amount for li in inv.line_items)
    if inv.line_items and abs(items_sum - inv.subtotal) > ROUNDING_TOLERANCE:
        issues.append(_issue("warning", "subtotal",
                             f"Line items add up to {items_sum}, subtotal is {inv.subtotal} (discount/shipping?)."))

    if inv.subtotal > 0:
        rate = inv.tax_amount / inv.subtotal     # effective tax rate on this invoice
        if not any(abs(rate - r) <= RATE_TOLERANCE for r in EXPECTED_TAX_RATES):
            issues.append(_issue("warning", "tax_amount",
                                 f"Effective tax rate {rate:.1%} is unusual - please check."))

    if not inv.vendor_name.strip():
        issues.append(_issue("warning", "vendor_name", "Vendor name is empty."))
    if not inv.invoice_number.strip():
        issues.append(_issue("warning", "invoice_number", "Invoice number is empty."))

    return issues


if __name__ == "__main__":
    # 1. Good data must come back clean.
    for name in ("laptop", "stationery"):
        issues = validate_extracted_fields(mock_extract(name))
        assert issues == [], issues
        print(f"✅ {name}: clean")

    # 2. Deliberately broken data must be caught with the right severity + field.
    def broken(mutate):
        d = mock_extract("laptop"); mutate(d)
        return validate_extracted_fields(d)

    cases = [
        ("total does not add up", lambda d: d.update(total=170000),       "error",   "total"),
        ("missing vendor key",    lambda d: d.pop("vendor_name"),         "error",   "vendor_name"),
        ("bad date format",       lambda d: d.update(date="10/11/2026"),  "error",   "date"),
        ("no line items",         lambda d: d.update(line_items=[]),      "error",   "line_items"),
        ("empty invoice number",  lambda d: d.update(invoice_number=""),  "warning", "invoice_number"),
        ("25% tax rate",          lambda d: d.update(tax_amount=37500, total=187500), "warning", "tax_amount"),
    ]
    for label, mutate, severity, field in cases:
        issues = broken(mutate)
        assert any(i["severity"] == severity and i["field"] == field for i in issues), (label, issues)
        print(f"✅ caught: {label}")