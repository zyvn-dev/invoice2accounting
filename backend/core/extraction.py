# backend/core/extraction.py
# Day 4: the extraction "contract" + a fake extractor.
# Day 5 swaps in a real Gemini call that returns this SAME shape.

import copy

REQUIRED_FIELDS = {            # field name -> allowed type(s)
    "vendor_name": str,
    "invoice_number": str,
    "date": str,               # ISO format YYYY-MM-DD (easy to sort/compare)
    "line_items": list,
    "subtotal": (int, float),
    "tax_amount": (int, float),
    "total": (int, float),
}
LINE_ITEM_FIELDS = ["description", "quantity", "unit_price", "amount"]

MOCK_INVOICES = {
    "laptop": {                # should become an ASSET (Day 7)
        "vendor_name": "Tech Zone Electronics",
        "invoice_number": "INV-2026-0142",
        "date": "2026-11-10",
        "line_items": [
            {"description": "Dell Latitude Laptop", "quantity": 1,
             "unit_price": 150000, "amount": 150000},
        ],
        "subtotal": 150000, "tax_amount": 27000, "total": 177000,  # 18% sales tax
    },
    "stationery": {            # should become an EXPENSE (Day 7)
        "vendor_name": "Lahore Stationers",
        "invoice_number": "LS-5531",
        "date": "2026-11-12",
        "line_items": [
            {"description": "A4 Paper Ream", "quantity": 5,
             "unit_price": 1400, "amount": 7000},
            {"description": "Ballpoint Pens (box)", "quantity": 2,
             "unit_price": 500, "amount": 1000},
        ],
        "subtotal": 8000, "tax_amount": 1440, "total": 9440,
    },
}

def mock_extract(sample: str = "laptop") -> dict:
    # deepcopy: the human-review step (Day 8) will EDIT this dict; without a
    # copy, edits would silently corrupt the constant above for the next call.
    return copy.deepcopy(MOCK_INVOICES[sample])


if __name__ == "__main__":
    # Quick self-check of our own mock data. Day 6 turns this into a real,
    # reusable validate_extracted_fields().
    for name in MOCK_INVOICES:
        data = mock_extract(name)
        for field, ftype in REQUIRED_FIELDS.items():
            assert field in data, f"{name}: missing {field}"
            assert isinstance(data[field], ftype), f"{name}: wrong type for {field}"
        for item in data["line_items"]:
            for f in LINE_ITEM_FIELDS:
                assert f in item, f"{name}: line item missing {f}"
        assert sum(i["amount"] for i in data["line_items"]) == data["subtotal"]
        assert data["subtotal"] + data["tax_amount"] == data["total"]
        print(f"✅ {name}: schema + arithmetic OK")
from pydantic import BaseModel

class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float

class InvoiceData(BaseModel):
    vendor_name: str
    invoice_number: str
    date: str
    line_items: list[LineItem]
    subtotal: float
    tax_amount: float
    total: float