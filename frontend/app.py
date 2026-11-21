# frontend/app.py
import html
import sys
import time
from datetime import date as date_cls
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st

from backend.core.account_suggester import candidate_accounts, suggest_account
from backend.core.chart_of_accounts import load_accounts
from backend.core.extraction import mock_extract
from backend.core.journal_engine import build_and_validate
from backend.core.ledger import DuplicateEntryError, account_ledger, get_connection, post_to_ledger, reverse_entry
from backend.core.llm_extractor import extract_fields
from backend.core.pending_transaction import CONFIRMED, PendingTransaction
from backend.core.reports import balance_sheet, income_statement, trial_balance
from backend.core.validators import has_errors
from frontend.style import inject_css
from preprocessing.preprocess import preprocess_image

RAW_DIR, PROC_DIR = ROOT / "data" / "raw", ROOT / "data" / "processed"
STEPS = ["Upload", "Review", "Journal entry", "Ledger"]
PAY_LABELS = {"cash": "Cash", "bank": "Bank / card", "credit": "On credit (pay later)"}
DEMO = {
    "laptop": ("1050", "A laptop serves the business for years, so it is capitalised as an asset."),
    "stationery": ("5000", "Paper and pens are used up in daily operations, so they are an expense."),
}

# Helper for custom cards
def feature_cards_html(active_step: int) -> str:
    cards = [
        ("1 · UPLOAD", "Photo or PDF", "Invoice or receipt"),
        ("2 · READ", "AI extraction", "Vendor, items, tax, total"),
        ("3 · REVIEW", "You decide", "Edit, pick account, confirm"),
        ("4 · POST", "Balanced entry", "Rules-based double entry")
    ]
    
    html_str = '<div class="cards-grid">'
    for i, (header, title, sub) in enumerate(cards, start=1):
        active_cls = "active" if i == active_step else ""
        html_str += f'''
        <div class="feature-card {active_cls}">
            <div class="card-header">{header}</div>
            <div class="card-big">{title}</div>
            <div class="card-sub">{sub}</div>
        </div>'''
    html_str += '</div>'
    return html_str

# ---------- small helpers ----------
def esc(x) -> str:
    return html.escape(str(x))

def fmt(x) -> str:
    return f"{Decimal(str(x)):,.2f}"

def num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0

def init_state() -> None:
    defaults = {"step": 1, "tx": None, "tx_id": 0, "edit_version": 0, "entry": None,
                "entry_issues": [], "raw_path": None, "clean_path": None, "is_demo": False,
                "posted_id": None, "dup_msg": None, "reversal_id": None}
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)

def reset() -> None:
    next_id = st.session_state.get("tx_id", 0) + 1
    st.session_state.clear()
    st.session_state["tx_id"] = next_id

def clean_items(df: pd.DataFrame) -> list[dict]:
    items = []
    for row in df.to_dict("records"):
        desc = row.get("description")
        desc = "" if desc is None or pd.isna(desc) else str(desc)
        nums = {k: (0.0 if pd.isna(row.get(k)) else float(row[k])) for k in ("quantity", "unit_price", "amount")}
        if not desc and not any(nums.values()):
            continue
        items.append({"description": desc, **nums})
    return items

# ---------- page pieces ----------
def render_header() -> None:
    hero = ""
    if st.session_state.step == 1 and st.session_state.get("page", "Process invoice") == "Process invoice":
        hero = ('<div class="hero"><h1>Snap an invoice.<br><em>Get the journal entry.</em></h1>'
                '<p>AI reads the document, you review it, and our accounting engine balances the books.</p></div>')
    st.markdown('<div class="topbar"><div class="logo">Invoice<span>2</span>Accounting</div>'
                '<div class="nav-pill">AI-assisted bookkeeping</div></div>' + hero, unsafe_allow_html=True)

def render_stepper(current: int) -> None:
    parts = ['<div class="stepper-wrapper"><div class="stepper-line"></div>']
    for i, name in enumerate(STEPS, start=1):
        cls = "done" if i < current else "active" if i == current else ""
        icon = "✓" if i < current else str(i)
        parts.append(
            f'<div class="step {cls}">'
            f'<div class="step-circle">{icon}</div>'
            f'<div class="step-text">{name}</div>'
            f'</div>'
        )
    parts.append('</div>')
    st.markdown("".join(parts), unsafe_allow_html=True)

def render_issues(issues: list[dict]) -> None:
    if not issues:
        st.markdown('<div class="issue ok">✅ No problems found.</div>', unsafe_allow_html=True)
        return
    rows = "".join(
        f'<div class="issue {"err" if i["severity"] == "error" else "warn"}">'
        f'{"❌" if i["severity"] == "error" else "⚠️"} <b>{esc(i["field"])}</b> — {esc(i["message"])}</div>'
        for i in issues)
    st.markdown(rows, unsafe_allow_html=True)

def metric_card(cls: str, label: str, value: str, sub: str) -> str:
    # Reusing feature-card styling for metrics
    return (f'<div class="feature-card"><div class="card-header" style="color:var(--slate-500)">{esc(label)}</div>'
            f'<div class="card-big" style="font-size:1.5rem">{esc(value)}</div><div class="card-sub">{esc(sub)}</div></div>')

def entry_table(entry: dict) -> str:
    rows = "".join(
        f'<tr><td>{esc(l["account_code"])}</td><td>{esc(l["account_name"])}</td>'
        f'<td class="num">{fmt(l["debit"]) if l["debit"] else ""}</td>'
        f'<td class="num">{fmt(l["credit"]) if l["credit"] else ""}</td></tr>' for l in entry["lines"])
    rows += (f'<tr class="total"><td></td><td>Total</td><td class="num">{fmt(entry["total_debit"])}</td>'
             f'<td class="num">{fmt(entry["total_credit"])}</td></tr>')
    return ('<table class="je"><thead><tr><th>Code</th><th>Account</th><th class="num">Debit (Rs)</th>'
            f'<th class="num">Credit (Rs)</th></tr></thead><tbody>{rows}</tbody></table>')

# ---------- step 1: upload + extract ----------
def run_extraction(uploaded, clean: bool, demo: bool, sample: str) -> None:
    raw_path = clean_path = None
    try:
        if demo:
            extracted = mock_extract(sample)
            code, why = DEMO[sample]
            suggestion = {"has_suggestion": True, "account_code": code, "reasoning": why}
        else:
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            PROC_DIR.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            suffix = Path(uploaded.name).suffix.lower()
            raw_path = RAW_DIR / f"upload_{stamp}{suffix}"
            raw_path.write_bytes(uploaded.getvalue())
            send_path = raw_path
            if clean and suffix != ".pdf":
                clean_path = PROC_DIR / f"upload_{stamp}_clean.jpg"
                with st.spinner("Cleaning the image…"):
                    preprocess_image(str(raw_path), str(clean_path))
                send_path = clean_path
            with st.spinner("AI is reading the invoice…"):
                extracted = extract_fields(str(send_path))
            with st.spinner("Choosing an account…"):
                suggestion = suggest_account(extracted)
    except Exception as e:
        st.error(f"Extraction failed: {e}\n\nTry again, or use offline demo mode below.")
        return
    st.session_state.update(
        tx=PendingTransaction.from_extraction(extracted, suggestion),
        tx_id=st.session_state.tx_id + 1, edit_version=0, raw_path=raw_path,
        clean_path=clean_path, is_demo=demo, step=2)
    st.rerun()

def view_upload() -> None:
    st.markdown(feature_cards_html(1), unsafe_allow_html=True)
    st.markdown("### 1 · Upload an invoice")
    
    uploaded = st.file_uploader("Invoice or receipt", type=["jpg", "jpeg", "png", "pdf"],
                                label_visibility="collapsed")
    clean = st.checkbox("Clean the image first (OpenCV: deskew, denoise, contrast)", value=True)
    
    with st.expander("Offline demo mode (no API call)"):
        demo = st.toggle("Use a built-in sample invoice instead of an upload")
        sample = st.selectbox("Sample", list(DEMO), disabled=not demo)
        
    ready = demo or uploaded is not None
    st.write("") # Spacing
    if st.button("Extract with AI →", type="primary", disabled=not ready):
        run_extraction(uploaded, clean, demo, sample)

# ---------- step 2: review ----------
def show_document() -> None:
    raw, clean = st.session_state.raw_path, st.session_state.clean_path
    st.markdown("#### The document")
    if raw is None:
        st.info("Demo data: there is no document image.")
    elif str(raw).endswith(".pdf"):
        st.info("PDF uploaded. Preview not shown.")
    elif clean:
        t1, t2 = st.tabs(["Original", "Cleaned (sent to AI)"])
        t1.image(str(raw))
        t2.image(str(clean))
    else:
        st.image(str(raw))

def confirm_and_build(tx: PendingTransaction) -> None:
    try:
        tx.confirm()
        entry, issues = build_and_validate(tx)
    except Exception as e:
        st.error(f"Could not generate the journal entry: {e}")
        return
    st.session_state.update(entry=entry, entry_issues=issues, step=3)
    st.rerun()

def view_review() -> None:
    tx: PendingTransaction = st.session_state.tx
    tid = st.session_state.tx_id
    
    if tx.status == CONFIRMED:
        st.error("This transaction is confirmed but its journal entry could not be built.")
        if st.button("Start over"):
            reset()
            st.rerun()
        return

    inv = tx.invoice
    st.markdown(feature_cards_html(3), unsafe_allow_html=True)
    st.markdown("### 2 · Review what the AI found")
    
    if st.session_state.is_demo:
        st.markdown('<span class="badge">DEMO DATA: no AI call was made</span>', unsafe_allow_html=True)

    left, right = st.columns([5, 7], gap="large")
    with left:
        show_document()
    with right:
        st.markdown("#### Extracted data")
        with st.form(f"edit_{tid}"):
            c1, c2 = st.columns(2)
            vendor = c1.text_input("Vendor", value=str(inv.get("vendor_name", "")), key=f"v_{tid}")
            number = c2.text_input("Invoice number", value=str(inv.get("invoice_number", "")), key=f"n_{tid}")
            date = st.text_input("Date (YYYY-MM-DD)", value=str(inv.get("date", "")), key=f"d_{tid}")
            
            cols = ["description", "quantity", "unit_price", "amount"]
            items_df = pd.DataFrame(inv.get("line_items", []), columns=cols).astype(
                {"quantity": "float64", "unit_price": "float64", "amount": "float64"})
            edited = st.data_editor(
                items_df, num_rows="dynamic", hide_index=True, use_container_width=True,
                key=f"items_{tid}_{st.session_state.edit_version}",
                column_config={"description": st.column_config.TextColumn("Description"),
                               "quantity": st.column_config.NumberColumn("Qty", format="%.2f"),
                               "unit_price": st.column_config.NumberColumn("Unit price", format="%.2f"),
                               "amount": st.column_config.NumberColumn("Amount", format="%.2f")})
            
            c3, c4, c5 = st.columns(3)
            subtotal = c3.number_input("Subtotal", value=num(inv.get("subtotal")), step=0.01, format="%.2f", key=f"s_{tid}")
            tax = c4.number_input("Sales tax", value=num(inv.get("tax_amount")), step=0.01, format="%.2f", key=f"t_{tid}")
            total = c5.number_input("Total", value=num(inv.get("total")), step=0.01, format="%.2f", key=f"tt_{tid}")
            submitted = st.form_submit_button("Apply edits & re-validate", type="secondary")
            
        if submitted:
            tx.edit("vendor_name", vendor.strip())
            tx.edit("invoice_number", number.strip())
            tx.edit("date", date.strip())
            tx.edit("line_items", clean_items(edited))
            tx.edit("subtotal", subtotal)
            tx.edit("tax_amount", tax)
            tx.edit("total", total)
            st.session_state.edit_version += 1
            st.rerun()

        st.markdown("#### Account & payment")
        accounts = candidate_accounts(load_accounts())
        labels = {a["code"]: f'{a["code"]} · {a["name"]} ({a["type"]})' for a in accounts}
        codes = list(labels)
        pick = st.selectbox("Debit account", codes, format_func=labels.get, key=f"acct_{tid}",
                            index=codes.index(tx.account_code) if tx.account_code in labels else None,
                            placeholder="Choose an account…")
        if pick and pick != tx.account_code:
            tx.select_account(pick)
            
        if tx.account_source == "llm" and tx.account_reasoning:
            st.markdown(f'<div class="note">💡 AI reasoning: {esc(tx.account_reasoning)}</div>', unsafe_allow_html=True)
        elif tx.account_code is None:
            st.markdown('<div class="note">The AI could not suggest an account. Please choose one.</div>', unsafe_allow_html=True)

        pay = st.radio("How was it paid?", list(PAY_LABELS), format_func=PAY_LABELS.get, horizontal=True,
                       key=f"pay_{tid}", index=list(PAY_LABELS).index(tx.payment_method) if tx.payment_method else None)
        if pay and pay != tx.payment_method:
            tx.set_payment_method(pay)

    st.markdown("#### Checks")
    render_issues(tx.issues)
    blockers = tx.blockers()
    if blockers:
        st.markdown('<div class="issue warn">To continue: ' + " ".join(esc(b) for b in blockers) + "</div>", unsafe_allow_html=True)
        
    st.write("")
    b1, b2, _ = st.columns([3, 2, 4])
    if b1.button("Confirm & generate journal entry →", type="primary", disabled=bool(blockers)):
        confirm_and_build(tx)
    if b2.button("Start over"):
        reset()
        st.rerun()

# ---------- step 3: journal entry (+ posting) ----------
def post_entry(allow_duplicate: bool = False) -> None:
    conn = get_connection()
    try:
        entry_id = post_to_ledger(conn, st.session_state.entry, allow_duplicate=allow_duplicate)
    except DuplicateEntryError as e:             # must come BEFORE the generic handler (it is a subclass)
        st.session_state.dup_msg = str(e)
        st.rerun()
    except Exception as e:
        st.error(f"Could not post: {e}")
        return
    finally:
        conn.close()
    st.session_state.update(posted_id=entry_id, dup_msg=None, step=4)
    st.rerun()

def view_journal() -> None:
    tx, entry, issues = st.session_state.tx, st.session_state.entry, st.session_state.entry_issues
    passed = not has_errors(issues)
    st.markdown("### 3 · Journal entry")
    if st.session_state.is_demo:
        st.markdown('<span class="badge">DEMO DATA</span>', unsafe_allow_html=True)
    st.markdown(
        '<div class="cards three">'
        + metric_card("c2", "TOTAL DEBIT", fmt(entry["total_debit"]), "Rs")
        + metric_card("c3", "TOTAL CREDIT", fmt(entry["total_credit"]), "Rs")
        + metric_card("ok" if passed else "bad", "VALIDATION", "Passed" if passed else "Failed", "independent checker")
        + "</div>", unsafe_allow_html=True)
    st.markdown(f'<div class="je-head">{esc(entry["date"])} · {esc(entry["description"])}</div>' + entry_table(entry),
                unsafe_allow_html=True)
    st.markdown("#### Checks")
    render_issues(issues)
    with st.expander("Audit trail (who changed what)"):
        who = "AI suggestion accepted" if tx.account_source == "llm" else "chosen by the user"
        st.write(f"Account: **{who}**")
        if tx.edit_log:
            st.dataframe(pd.DataFrame(tx.edit_log).astype(str), hide_index=True, use_container_width=True)
        else:
            st.caption("No manual edits were made to the extracted data.")

    dup_msg = st.session_state.dup_msg
    if dup_msg:
        st.markdown(f'<div class="issue warn">⚠️ {esc(dup_msg)} Only continue if this is a different invoice.</div>',
                    unsafe_allow_html=True)
    b1, b2, _ = st.columns([3, 3, 3])
    if dup_msg:
        if b1.button("Post anyway (not a duplicate)"):
            post_entry(allow_duplicate=True)
    elif b1.button("Post to ledger →", type="primary", disabled=not passed):
        post_entry()
    if b2.button("Process another invoice"):
        reset()
        st.rerun()

# ---------- step 4: ledger ----------
def balance_text(balance: Decimal, normal: str) -> str:
    # a negative running balance means the account sits on its OPPOSITE side
    side = normal if balance >= 0 else ("Credit" if normal == "Debit" else "Debit")
    return f"{fmt(abs(balance))} {'Dr' if side == 'Debit' else 'Cr'}"

def view_ledger() -> None:
    entry_id, tid = st.session_state.posted_id, st.session_state.tx_id
    accounts = load_accounts()
    st.markdown("### 4 · Ledger")
    st.markdown(f'<div class="issue ok">✅ Entry <b>#{entry_id}</b> is posted. Posted entries can never be edited or deleted.</div>',
                unsafe_allow_html=True)
    labels = {a["code"]: f'{a["code"]} · {a["name"]}' for a in accounts}
    codes = list(labels)
    first = st.session_state.entry["lines"][0]["account_code"]
    pick = st.selectbox("View the ledger of account", codes, format_func=labels.get,
                        index=codes.index(first) if first in codes else 0, key=f"ledger_acct_{tid}")
    conn = get_connection()
    try:
        data = account_ledger(conn, pick, accounts)
    finally:
        conn.close()
    normal = data["account"]["normal_balance"]
    st.markdown(
        '<div class="cards three">'
        + metric_card("c2", "CLOSING BALANCE", balance_text(data["closing_balance"], normal), "Rs")
        + metric_card("c3", "NORMAL BALANCE", normal, data["account"]["type"])
        + metric_card("c1", "ENTRIES", str(len(data["rows"])), "lines in this account")
        + "</div>", unsafe_allow_html=True)
    if data["rows"]:
        rows = "".join(
            f'<tr><td>{esc(r["date"])}</td><td>#{r["entry_id"]}</td><td>{esc(r["description"])}</td>'
            f'<td class="num">{fmt(r["debit"]) if r["debit"] else ""}</td>'
            f'<td class="num">{fmt(r["credit"]) if r["credit"] else ""}</td>'
            f'<td class="num">{esc(balance_text(r["balance"], normal))}</td></tr>' for r in data["rows"])
        st.markdown('<table class="je"><thead><tr><th>Date</th><th>Entry</th><th>Description</th>'
                    '<th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th></tr></thead>'
                    f'<tbody>{rows}</tbody></table>', unsafe_allow_html=True)
    else:
        st.caption("No postings in this account yet.")

    with st.expander("Made a mistake? Post a reversing entry"):
        st.caption("Posted entries are never edited. A reversing entry cancels the original; then you can process the corrected invoice.")
        done = st.session_state.reversal_id
        if done:
            st.markdown(f'<div class="issue ok">Entry #{done} reverses entry #{entry_id}.</div>', unsafe_allow_html=True)
        elif st.button("Reverse this entry"):
            conn = get_connection()
            try:
                rid = reverse_entry(conn, entry_id)
            except Exception as e:
                st.error(f"Could not reverse: {e}")
            else:
                st.session_state.reversal_id = rid
                st.rerun()
            finally:
                conn.close()
    if st.button("Process another invoice", type="primary"):
        reset()
        st.rerun()

# ---------- reports page ----------
def amt(x: Decimal) -> str:                # negatives in brackets, as accountants write them
    return f"({fmt(-x)})" if x < 0 else fmt(x)

def money_cell(x: Decimal) -> str:         # blank instead of 0.00 in the trial balance columns
    return "" if x == 0 else amt(x)

def html_table(headers: list[str], rows: list, numeric_from: int = 1) -> str:
    """rows = [(cells, kind)] where kind is "", "head" or "total". Columns from numeric_from on are right-aligned."""
    head = "".join(f'<th class="{"num" if i >= numeric_from else ""}">{esc(h)}</th>' for i, h in enumerate(headers))
    body = ""
    for cells, kind in rows:
        tds = ""
        for i, c in enumerate(cells):
            text = esc(c)
            if kind in ("head", "total") and text:
                text = f"<b>{text}</b>"
            tds += f'<td class="{"num" if i >= numeric_from else ""}">{text}</td>'
        body += f'<tr class="{"total" if kind == "total" else ""}">{tds}</tr>'
    return f'<table class="je"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'

def section(title: str, items: list[dict], total_label: str, total: Decimal) -> list:
    rows = [([title, ""], "head")]
    rows += [([f'{r["code"]} · {r["name"]}' if r["code"] else r["name"], amt(r["amount"])], "") for r in items] \
            or [(["No entries", ""], "")]
    rows.append(([total_label, amt(total)], "total"))
    return rows

def view_reports() -> None:
    st.markdown("### Financial reports")
    st.caption("Calculated live from the posted ledger. Nothing on this page can be edited.")
    date_from = date_to = None
    if st.checkbox("Limit to a date range", key="rep_limit"):
        c1, c2 = st.columns(2)
        d1 = c1.date_input("From (profit & loss)", value=date_cls.today().replace(day=1), key="rep_from")
        d2 = c2.date_input("To / as-of date", value=date_cls.today(), key="rep_to")
        if d1 > d2:
            st.error("'From' must not be after 'To'.")
            return
        date_from, date_to = d1.isoformat(), d2.isoformat()
    conn = get_connection()
    try:
        tb = trial_balance(conn, date_to)
        pl = income_statement(conn, date_from, date_to)
        bs = balance_sheet(conn, date_to)
    except Exception as e:
        st.error(f"Could not build the reports: {e}")
        return
    finally:
        conn.close()

    t1, t2, t3 = st.tabs(["Trial balance", "Profit & loss", "Balance sheet"])
    with t1:
        if not tb["rows"]:
            st.info("Nothing posted yet. Process an invoice and post it to the ledger first.")
        else:
            ok = tb["balanced"]
            st.markdown('<div class="cards three">'
                        + metric_card("c2", "TOTAL DEBIT", fmt(tb["total_debit"]), "Rs")
                        + metric_card("c3", "TOTAL CREDIT", fmt(tb["total_credit"]), "Rs")
                        + metric_card("ok" if ok else "bad", "BALANCE CHECK", "Balanced" if ok else "Out of balance", "debits = credits")
                        + "</div>", unsafe_allow_html=True)
            rows = [([r["code"], r["name"], r["type"], money_cell(r["debit"]), money_cell(r["credit"])], "") for r in tb["rows"]]
            rows.append((["", "Total", "", fmt(tb["total_debit"]), fmt(tb["total_credit"])], "total"))
            st.markdown(html_table(["Code", "Account", "Type", "Debit (Rs)", "Credit (Rs)"], rows, numeric_from=3),
                        unsafe_allow_html=True)
    with t2:
        net = pl["net_income"]
        st.markdown('<div class="cards three">'
                    + metric_card("c2", "TOTAL REVENUE", fmt(pl["total_revenue"]), "Rs")
                    + metric_card("c3", "TOTAL EXPENSES", fmt(pl["total_expenses"]), "Rs")
                    + metric_card("ok" if net >= 0 else "bad", "NET PROFIT" if net >= 0 else "NET LOSS", fmt(abs(net)), "Rs")
                    + "</div>", unsafe_allow_html=True)
        rows = (section("Revenue", pl["revenue"], "Total revenue", pl["total_revenue"])
                + section("Expenses", pl["expenses"], "Total expenses", pl["total_expenses"])
                + [(["Net profit" if net >= 0 else "Net loss", amt(net)], "total")])
        st.markdown(html_table(["Item", "Amount (Rs)"], rows), unsafe_allow_html=True)
        st.caption("Version 1 processes purchase invoices, so revenue appears only if revenue entries have been posted.")
    with t3:
        ok = bs["balanced"]
        liab_equity = bs["total_liabilities"] + bs["total_equity"]
        st.markdown('<div class="cards three">'
                    + metric_card("c2", "TOTAL ASSETS", fmt(bs["total_assets"]), "Rs")
                    + metric_card("c3", "LIABILITIES + EQUITY", fmt(liab_equity), "Rs")
                    + metric_card("ok" if ok else "bad", "BALANCE CHECK", "Balanced" if ok else "Out of balance", "assets = liabilities + equity")
                    + "</div>", unsafe_allow_html=True)
        equity_items = bs["equity"] + [{"code": "", "name": "Accumulated earnings (net profit to date)", "amount": bs["earnings"]}]
        rows = (section("Assets", bs["assets"], "Total assets", bs["total_assets"])
                + section("Liabilities", bs["liabilities"], "Total liabilities", bs["total_liabilities"])
                + section("Equity", equity_items, "Total equity", bs["total_equity"])
                + [(["Total liabilities + equity", amt(liab_equity)], "total")])
        st.markdown(html_table(["Item", "Amount (Rs)"], rows), unsafe_allow_html=True)
        st.markdown("#### Checks")
        render_issues(bs["warnings"])

# ---------- main ----------
def main() -> None:
    st.set_page_config(page_title="Invoice2Accounting", page_icon="🧾", layout="wide")   # must be the FIRST st call
    inject_css()
    init_state()
    if st.session_state.step > 1 and st.session_state.tx is None:
        st.session_state.step = 1                     # safety: never show step 2+ without data
    render_header()
    page = st.radio("Page", ["Process invoice", "Reports"], horizontal=True,
                    key="page", label_visibility="collapsed")
    if page == "Reports":
        view_reports()
        return
    render_stepper(st.session_state.step)
    {1: view_upload, 2: view_review, 3: view_journal, 4: view_ledger}[st.session_state.step]()

main()