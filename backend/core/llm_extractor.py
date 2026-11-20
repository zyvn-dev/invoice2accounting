# backend/core/llm_extractor.py
# Image/PDF -> structured invoice dict (Gemini), then validated (Day 6).
import json, mimetypes, sys
from google.genai import types
from backend.core.extraction import InvoiceData
from backend.core.llm_client import generate_json
from backend.core.validators import validate_extracted_fields

PROMPT = """You are reading a purchase invoice or receipt from a Pakistani business.
Extract the fields defined in the schema. Rules:
- vendor_name is the SELLER who issued the invoice, not the customer ("Bill To").
- Copy values exactly as printed. Never guess or invent. If a field is not
  visible, use "" for text and 0 for numbers.
- Exception for line items: if a row shows only an amount (no quantity or unit
  price), set quantity = 1 and unit_price = that amount.
- Numbers must be plain numbers: no commas, no currency symbols
  (e.g. "Rs. 1,50,000" -> 150000).
- Dates on Pakistani invoices are normally DAY-first (DD/MM/YYYY): read 11/02/2019
  as 11 February 2019, unless other dates on the document prove month-first.
  Output the date as ISO YYYY-MM-DD.
- tax_amount is the sales tax / GST charged in rupees (not the percentage).
- One entry in line_items per product/service row."""

def extract_fields(file_path: str) -> dict:
    mime_type = mimetypes.guess_type(file_path)[0] or "image/jpeg"
    with open(file_path, "rb") as f:
        part = types.Part.from_bytes(data=f.read(), mime_type=mime_type)
    return generate_json([PROMPT, part], InvoiceData)

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/processed/sample1_clean.jpg"
    result = extract_fields(path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    issues = validate_extracted_fields(result)
    print("Issues:", issues if issues else "none ✅")