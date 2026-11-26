# AI-Assisted Invoice-to-Accounting Transaction Processing System

Converts a photo or PDF of an invoice/receipt into a validated double-entry journal entry, with a human
reviewing every step. Final Year Project, BSCS, Lahore Garrison University.
Team: Dawood Sultan, Muhammad Zain Umer. Supervisor: Sir Umar Ahmad. Co-supervisor: Muhammad Umer Farooq.

## How it works
1. Upload an image or PDF. 2. OpenCV cleans it (deskew, denoise, contrast). 3. Gemini extracts the fields.
4. The AI suggests an account from a fixed Chart of Accounts. 5. **You** review, edit and confirm.
6. A rule-based engine builds a balanced journal entry. 7. An independent validator re-checks it.
8. It is posted to a SQLite ledger, and the trial balance, P&L and balance sheet update.

## Setup (Windows PowerShell, Python 3.11+)
    python -m venv venv
    venv\Scripts\activate
    pip install -r requirements.txt
    copy .env.example .env

Edit `.env` and set `LLM_API_KEY` to your Gemini API key. Local `.env` files are ignored by Git;
`.env.example` is a placeholder template and is the only environment file intended for version control.
Never commit API keys or other credentials.

## Run the app
    streamlit run frontend/app.py

Try it without the API: **Offline demo mode** on the first screen. To fill the reports with sample data:

    python -m backend.core.demo_data          # only works on an EMPTY ledger
    # dev reset: delete data\ledger.db

Optional health endpoint: `uvicorn backend.main:app --port 8000` then open /health.

## Tests
    python -m backend.core.chart_of_accounts
    python -m backend.core.validators
    python -m backend.core.pending_transaction
    python -m backend.core.journal_engine
    python -m backend.core.journal_validator
    python -m backend.core.ledger
    python -m backend.core.reports
    python -m tests.test_end_to_end                                  # whole pipeline, offline
    python -m backend.core.account_suggester                         # 3 live API calls
    python -m tests.test_end_to_end --live data/samples/sample1.jpg  # real invoice, real API

## Project layout
    backend/core/   accounting logic: chart_of_accounts, extraction, llm_client, llm_extractor, validators,
                    account_suggester, pending_transaction, journal_engine, journal_validator, ledger, reports
    backend/main.py FastAPI health endpoint
    frontend/       Streamlit UI (app.py, style.py, assets/)
    preprocessing/  OpenCV image cleanup
    data/           accounts.json (Chart of Accounts), samples/, ledger.db (generated, git-ignored)
    tests/          end-to-end test       docs/   SRS and test checklist

## Known limitations (version 1)
Purchase documents only; one account per invoice; credit notes, returns and partial payments are not
modelled; single currency (PKR); single user and company; sales tax only; no period closing.
The free Gemini tier is rate-limited, and Google may use free-tier data: use dummy invoices only.