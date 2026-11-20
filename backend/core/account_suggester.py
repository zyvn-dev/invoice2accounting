# backend/core/account_suggester.py
# Day 7: LLM proposes ONE account from the Chart of Accounts; code verifies it.

from pydantic import BaseModel
from backend.core.chart_of_accounts import load_accounts, get_account_by_code
from backend.core.llm_client import generate_json
from backend.core.extraction import mock_extract

# Assets that can be BOUGHT on an invoice: Office Equipment, Computer Equipment, Prepaid Expenses.
# (Cash/Bank/Input Tax/Payable are added by the journal engine, never chosen here.)
PURCHASE_ASSET_CODES = {"1040", "1050", "1060"}
SYSTEM_ACCOUNT_CODES = {"5060"}   # used by the journal engine only

class AccountSuggestion(BaseModel):      # the reply shape we force on the LLM
    account_code: str
    reasoning: str

def candidate_accounts(accounts: list[dict]) -> list[dict]:
    return [a for a in accounts
            if (a["type"] == "Expense" or a["code"] in PURCHASE_ASSET_CODES)
            and a["code"] not in SYSTEM_ACCOUNT_CODES]

def build_prompt(invoice: dict, candidates: list[dict]) -> str:
    account_lines = "\n".join(
        f'{a["code"]} | {a["name"]} | {a["type"]} | {a["description"]}' for a in candidates)
    item_lines = "\n".join(
        f'- {li["description"]} (qty {li["quantity"]}, amount {li["amount"]})'
        for li in invoice["line_items"])
    vendor = invoice["vendor_name"]
    return f"""You are an accountant classifying a PURCHASE invoice (our business is the buyer).
Choose exactly ONE account code from the list that this purchase should be debited to.

Allowed accounts (code | name | type | description):
{account_lines}

Guidance: durable items used for more than a year (equipment, computers) are ASSETS;
consumables, services and repairs are EXPENSES.
Use ONLY a code from the list; never invent one. Explain in one or two plain sentences.

Vendor: {vendor}
Items:
{item_lines}"""

def _no_suggestion(reason: str) -> dict:
    return {"account_code": None, "account_name": None, "reasoning": reason, "has_suggestion": False}

def resolve_suggestion(raw: dict, accounts: list[dict], candidates: list[dict]) -> dict:
    """The HARD LOCK: pure function (no API), so it can be tested offline."""
    code = str(raw.get("account_code", "")).strip()
    if code not in {a["code"] for a in candidates}:
        return _no_suggestion(f"Model proposed '{code}', which is not an allowed account - choose manually.")
    acc = get_account_by_code(accounts, code)
    return {"account_code": code, "account_name": acc["name"],
            "reasoning": raw.get("reasoning", ""), "has_suggestion": True}

def suggest_account(invoice: dict, accounts: list[dict] | None = None) -> dict:
    accounts = accounts or load_accounts()
    candidates = candidate_accounts(accounts)
    try:
        raw = generate_json([build_prompt(invoice, candidates)], AccountSuggestion)
    except Exception as e:   # deliberately broad: ANY failure must degrade to "user picks", not crash the UI
        return _no_suggestion(f"LLM call failed ({type(e).__name__}) - choose manually.")
    return resolve_suggestion(raw, accounts, candidates)


if __name__ == "__main__":
    accounts = load_accounts()
    candidates = candidate_accounts(accounts)

    # Part 1: OFFLINE, no API. Proves the hard lock works.
    ok = resolve_suggestion({"account_code": "5040", "reasoning": "repairs"}, accounts, candidates)
    assert ok["has_suggestion"] and ok["account_name"] == "Repairs & Maintenance Expense"
    for bad in ("9999", "4000", "5060"):   # 9999 = hallucinated; 4000 = wrong type; 5060 = system account
        r = resolve_suggestion({"account_code": bad, "reasoning": "x"}, accounts, candidates)
        assert not r["has_suggestion"] and r["account_code"] is None
    print("✅ guard rails: valid code accepted, hallucinated/wrong-type/system account rejected\n")

    # Part 2: LIVE, 3 API calls. Eyeball the answers.
    east_repair = {"vendor_name": "East Repair Inc.", "line_items": [
        {"description": "Front and rear brake cables", "quantity": 1, "amount": 100.0},
        {"description": "New set of pedal arms", "quantity": 2, "amount": 30.0},
        {"description": "Labor 3hrs", "quantity": 3, "amount": 15.0}]}
    for name, inv in [("laptop", mock_extract("laptop")),
                      ("stationery", mock_extract("stationery")),
                      ("east repair", east_repair)]:
        s = suggest_account(inv, accounts)
        print(f"{name:12} -> {s['account_code']} {s['account_name']}\n{'':12}    why: {s['reasoning']}")