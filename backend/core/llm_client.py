# backend/core/llm_client.py
# ONE place that talks to Gemini: key loading, retries, JSON parsing.
import json
import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()
MAX_RETRIES = 3

def generate_json(contents: list, schema) -> dict:
    api_key = os.getenv("LLM_API_KEY")
    model = os.getenv("LLM_MODEL", "gemini-3.8-flash")
    if not api_key:
        raise RuntimeError("LLM_API_KEY missing - add it to .env")

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        temperature=0,
    )
    for attempt in range(MAX_RETRIES):
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
            return json.loads(response.text)
        except errors.APIError as e:
            retryable = getattr(e, 'code', None) == 429 or (getattr(e, 'code', 0) or 0) >= 500
            if not retryable or attempt == MAX_RETRIES - 1:
                raise
            wait = 10 * (2 ** attempt)
            print(f"API error {e.code}; retrying in {wait}s...")
            time.sleep(wait)