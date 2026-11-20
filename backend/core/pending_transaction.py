# backend/core/pending_transaction.py
# Day 8: the object that travels through the human-review step.

import copy
from dataclasses import dataclass, field   # dataclass auto-writes __init__ for plain data holders
from datetime import datetime

from backend.core.chart_of_accounts import load_accounts
from backend.core.account_suggester import candidate_accounts
from backend.core.validators import validate_extracted_fields
from backend.core.extraction import mock_extract

PENDING_REVIEW = "pending_review"
CONFIRMED = "confirmed"
PAYMENT_METHODS = ("cash", "bank", "credit")
EDITABLE_FIELDS = ("vendor_name", "invoice_number", "date", "line_items",
                   "subtotal", "tax_amount", "total")

@dataclass
class PendingTransaction:
    invoice: dict                           # extracted data: the thing the user edits
    account_code: str | None = None
    account_source: str | None = None       # "llm" = user kept suggestion, "user" = chose/overrode
    account_reasoning: str = ""
    payment_method: str | None = None       # "cash" | "bank" | "credit"
    status: str = PENDING_REVIEW
    issues: list = field(default_factory=list)      # latest validation result
    edit_log: list = field(default_factory=list)    # audit trail of user edits
    confirmed_at: str | None = None

    @classmethod
    def from_extraction(cls, extracted: dict, suggestion: dict) -> "PendingTransaction":
        # deepcopy: edits must never change the original extraction result
        tx = cls(invoice=copy.deepcopy(extracted))
        if suggestion.get("has_suggestion"):
            tx.account_code = suggestion["account_code"]
            tx.account_source = "llm"
            tx.account_reasoning = suggestion.get("reasoning", "")
        tx.issues = validate_extracted_fields(tx.invoice)
        return tx

    def _require_pending(self):
        if self.status != PENDING_REVIEW:     # confirmed = frozen
            raise ValueError("Transaction is confirmed and cannot be changed.")

    def edit(self, field_name: str, value):
        self._require_pending()
        if field_name not in EDITABLE_FIELDS:  # catches typos instead of silently adding a new key
            raise ValueError(f"'{field_name}' is not an editable field.")
        old = self.invoice.get(field_name)
        if old == value:
            return                             # no change, nothing to log
        self.invoice[field_name] = value
        self.edit_log.append({"field": field_name, "old": old, "new": value})
        self.issues = validate_extracted_fields(self.invoice)   # re-check after EVERY edit

    def select_account(self, code: str):
        self._require_pending()
        allowed = {a["code"] for a in candidate_accounts(load_accounts())}
        if code not in allowed:
            raise ValueError(f"Account '{code}' is not allowed for a purchase.")
        if code != self.account_code:          # agreeing with the suggestion keeps source = "llm"
            self.account_code = code
            self.account_source = "user"

    def set_payment_method(self, method: str):
        self._require_pending()
        if method not in PAYMENT_METHODS:
            raise ValueError(f"Payment method must be one of {PAYMENT_METHODS}.")
        self.payment_method = method

    def blockers(self) -> list[str]:
        """Reasons confirm() would fail. The UI (Day 11) shows these and disables the button."""
        out = []
        errors = [i for i in self.issues if i["severity"] == "error"]
        if errors:
            out.append(f"{len(errors)} validation error(s) must be fixed.")
        if self.account_code is None:
            out.append("Select an account.")
        if self.payment_method is None:
            out.append("Choose a payment method.")
        return out                             # warnings are deliberately NOT blockers

    def confirm(self):
        self._require_pending()
        problems = self.blockers()
        if problems:
            raise ValueError(" ".join(problems))
        self.status = CONFIRMED
        self.confirmed_at = datetime.now().isoformat(timespec="seconds")


if __name__ == "__main__":
    def expect_error(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return
        raise AssertionError(f"{fn.__name__}{args} should have raised ValueError")

    suggestion = {"has_suggestion": True, "account_code": "1050", "reasoning": "durable asset"}

    # 1. Happy path
    tx = PendingTransaction.from_extraction(mock_extract("laptop"), suggestion)
    assert tx.status == PENDING_REVIEW and tx.account_source == "llm"
    assert tx.blockers() == ["Choose a payment method."]
    expect_error(tx.confirm)                    # cannot confirm yet
    tx.set_payment_method("credit")
    assert tx.blockers() == []
    tx.confirm()
    assert tx.status == CONFIRMED
    expect_error(tx.edit, "total", 1)           # frozen after confirmation
    print("✅ happy path: create -> payment method -> confirm -> frozen")

    # 2. Edit path: an error blocks confirm until fixed; override is tracked
    tx = PendingTransaction.from_extraction(mock_extract("laptop"), suggestion)
    tx.set_payment_method("bank")
    tx.edit("total", 170000)                    # user typo -> subtotal + tax != total
    assert any("validation error" in b for b in tx.blockers())
    expect_error(tx.confirm)
    tx.edit("total", 177000)                    # user fixes it
    assert tx.blockers() == []
    tx.select_account("5010")                   # user overrides the LLM
    assert tx.account_source == "user" and len(tx.edit_log) == 2
    print("✅ edit path: error blocks, fix clears, override tracked")

    # 3. Guard rails
    expect_error(tx.select_account, "4000")     # Sales Revenue is not valid on a purchase
    expect_error(tx.set_payment_method, "barter")
    expect_error(tx.edit, "vendr_name", "x")    # typo'd field name
    print("✅ guard rails")

    # 4. No LLM suggestion -> user must choose
    tx = PendingTransaction.from_extraction(mock_extract("stationery"), {"has_suggestion": False})
    assert "Select an account." in tx.blockers()
    print("✅ no-suggestion fallback")