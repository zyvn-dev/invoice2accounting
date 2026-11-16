# backend/core/llm_extractor.py
# Day 5: Sends an image/PDF to Gemini and returns structured JSON.

import json
import mimetypes
import os
import sys
import time
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

# 1. Load environment variables (.env)
# Tell dotenv to look exactly 2 folders up from this file
current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.abspath(os.path.join(current_dir, "..", ".."))
load_dotenv(os.path.join(root_dir, ".env"))

# 2. Define the Pydantic Schema (This is the exact shape we want back)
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

# 3. The Prompt
PROMPT = """You are reading a purchase invoice or receipt from a Pakistani business.
Extract the fields defined in the schema. Rules:
- Copy values exactly as printed. Never guess or invent. If a field is not
  visible, use "" for text and 0 for numbers.
- Numbers must be plain numbers: no commas, no currency symbols
  (e.g. "Rs. 1,50,000" -> 150000).
- date must be ISO format YYYY-MM-DD.
- tax_amount is the sales tax / GST charged in rupees (not the percentage).
- One entry in line_items per product/service row."""

MAX_RETRIES = 3

def extract_fields(file_path: str) -> dict:
    api_key = os.getenv("LLM_API_KEY")
    model = os.getenv("LLM_MODEL", "gemini-3.8-flash")
    
    if not api_key:
        raise RuntimeError("LLM_API_KEY missing - add it to your .env file")

    # Guess mime type (.jpg, .png, .pdf)
    mime_type = mimetypes.guess_type(file_path)[0] or "image/jpeg"
    
    with open(file_path, "rb") as f:
        # Wrap the raw file bytes so they can travel inside the request
        part = types.Part.from_bytes(data=f.read(), mime_type=mime_type)

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",   # Reply must be JSON
        response_schema=InvoiceData,             # ...matching this schema
        temperature=0,                           # Least random = most repeatable
    )

    for attempt in range(MAX_RETRIES):
        try:
            response = client.models.generate_content(
                model=model, contents=[PROMPT, part], config=config
            )
            return json.loads(response.text)
        except errors.APIError as e:
            # Retry only on 429 (rate limit) or 5xx (server error)
            retryable = getattr(e, 'code', None) == 429 or (getattr(e, 'code', 0) or 0) >= 500
            if not retryable or attempt == MAX_RETRIES - 1:
                raise  # Fail loudly if bad key/request or out of retries
            
            wait = 10 * (2 ** attempt)  # 10s, 20s
            print(f"API error {e.code}; retrying in {wait}s...")
            time.sleep(wait)

# 4. Run directly from terminal for testing
if __name__ == "__main__":
    # If no file path is provided in terminal, use a default (update this to your actual image path)
    path = sys.argv[1] if len(sys.argv) > 1 else "data/samples/sample1.jpg"
    
    print(f"Reading file: {path}")
    result = extract_fields(path)
    print(json.dumps(result, indent=2, ensure_ascii=False))

    # Quick math checks
    items_sum = sum(i["amount"] for i in result["line_items"])
    print("items sum == subtotal:  ", abs(items_sum - result["subtotal"]) < 0.01)
    print("subtotal + tax == total:", abs(result["subtotal"] + result["tax_amount"] - result["total"]) < 0.01)