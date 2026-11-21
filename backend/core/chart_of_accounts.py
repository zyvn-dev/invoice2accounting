# backend/core/chart_of_accounts.py
# Loads the fixed Chart of Accounts. This is the single source of truth
# that account-suggestion (Day 7) and validation (Day 10) will both check
# against. Nothing downstream is allowed to invent a code not in this file.

import json
import os
from pathlib import Path

ACCOUNTS_PATH = str(Path(__file__).resolve().parents[2] / "data" / "accounts.json")
# __file__ = .../backend/core/chart_of_accounts.py -> parents[2] = project root,
# so the path works no matter which folder the program is launched from.
# System accounts with special meaning to the engine and the validators
INPUT_TAX_CODE = "1030"
ROUNDING_CODE = "5060"
PAYMENT_CODES = {"1000", "1010", "2000"}   # Cash, Bank, Accounts Payable

def load_accounts(path: str = ACCOUNTS_PATH) -> list[dict]:
    with open(path, "r") as f:
        accounts = json.load(f)

    codes_seen = set()
    for acc in accounts:
        if acc["code"] in codes_seen:
            raise ValueError(f"Duplicate account code: {acc['code']}")
        codes_seen.add(acc["code"])

    return accounts


def get_account_by_code(accounts: list[dict], code: str) -> dict | None:
    for acc in accounts:
        if acc["code"] == code:
            return acc
    return None


def get_accounts_by_type(accounts: list[dict], acc_type: str) -> list[dict]:
    return [a for a in accounts if a["type"] == acc_type]


if __name__ == "__main__":
    accounts = load_accounts()
    print(f"Loaded {len(accounts)} accounts, no duplicate codes.\n")

    for acc_type in ["Asset", "Liability", "Equity", "Revenue", "Expense"]:
        group = get_accounts_by_type(accounts, acc_type)
        print(f"-- {acc_type} ({len(group)}) --")
        for acc in group:
            print(
                f"  {acc['code']}  {acc['name']:<28} normal balance: {acc['normal_balance']}"
            )
        print()