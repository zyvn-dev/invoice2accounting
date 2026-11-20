# backend/core/extraction.py
# The extraction "contract": ONE schema (InvoiceData) shared by the LLM call
# (Day 5), the validator (Day 6) and later the UI. Plus mock data for offline tests.

import copy
from pydantic import BaseModel   # defines data shapes as classes; also validates them

class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float

class InvoiceData(BaseModel):
    vendor_name: str
    invoice_number: str
    date: str            # YYYY-MM-DD
    line_items: list[LineItem]
    subtotal: float
    tax_amount: float
    total: float

MOCK_INVOICES = {
    "laptop": {
        "vendor_name": "Tech Zone Electronics", "invoice_number": "INV-2026-0142",
        "date": "2026-11-10",
        "line_items": [{"description": "Dell Latitude Laptop", "quantity": 1,
                        "unit_price": 150000, "amount": 150000}],
        "subtotal": 150000, "tax_amount": 27000, "total": 177000,
    },
    "stationery": {
        "vendor_name": "Lahore Stationers", "invoice_number": "LS-5531",
        "date": "2026-11-12",
        "line_items": [
            {"description": "A4 Paper Ream", "quantity": 5, "unit_price": 1400, "amount": 7000},
            {"description": "Ballpoint Pens (box)", "quantity": 2, "unit_price": 500, "amount": 1000},
        ],
        "subtotal": 8000, "tax_amount": 1440, "total": 9440,
    },
}

def mock_extract(sample: str = "laptop") -> dict:
    return copy.deepcopy(MOCK_INVOICES[sample])   # copy so UI edits never corrupt the constants