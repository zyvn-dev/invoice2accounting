# frontend/style.py
import base64
import mimetypes
from pathlib import Path
import streamlit as st

ASSETS = Path(__file__).resolve().parent / "assets"

# If no image is found, fallback to the premium deep slate gradient
FALLBACK_BG = "radial-gradient(circle at 50% 0%, #1E293B 0%, #0F172A 70%)"

# Overlay to keep the image visible but muted
OVERLAY = "linear-gradient(135deg, rgba(15, 23, 42, 0.90) 0%, rgba(15, 23, 42, 0.80) 100%)"

@st.cache_data(show_spinner=False)
def _encode(path: str, mtime: float) -> str:
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(Path(path).read_bytes()).decode()

def _background() -> str:
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = ASSETS / f"background.{ext}"
        if p.exists():
            return f'{OVERLAY}, url("{_encode(str(p), p.stat().st_mtime)}")'
    return FALLBACK_BG

def inject_css() -> None:
    CSS = """
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    
    :root {
        --slate-900: #0F172A;
        --slate-800: #1E293B;
        --slate-500: #64748B;
        --slate-200: #E2E8F0;
        --slate-50: #F8FAFC;
        --indigo-600: #4F46E5;
        --indigo-50: #EEF2FF;
        --emerald-500: #10B981;
        --emerald-50: #ECFDF5;
        --rose-500: #F43F5E;
        --rose-50: #FFF1F2;
    }

    /* Global Font & Background */
    .stApp, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp label, .stApp li, .stApp button, .stApp input, .stApp textarea, .stApp td, .stApp th {
        font-family: 'Inter', sans-serif !important;
    }
    
    /* Dynamic Background with Overlay */
    .stApp {
        background: __BG__ !important;
        background-size: cover !important;
        background-position: center !important;
        background-attachment: fixed !important;
    }

    /* Hide Streamlit Clutter */
    [data-testid="stHeader"] { background: transparent !important; }
    #MainMenu, footer, header { visibility: hidden !important; }
    
    /* Main Floating Glass Card */
    .block-container {
        max-width: 1100px !important;
        margin: 4rem auto 2rem !important;
        padding: 3rem 4rem !important;
        
        /* Glassmorphism Magic */
        background: rgba(255, 255, 255, 0.85) !important; 
        backdrop-filter: blur(20px) !important;
        -webkit-backdrop-filter: blur(20px) !important; /* Safari support */
        border: 1px solid rgba(255, 255, 255, 0.6) !important;
        
        border-radius: 24px !important;
        box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.3) !important;
    }

    /* Typography */
    h1, h2, h3, h4 { color: var(--slate-800) !important; font-weight: 600 !important; }
    p, li { color: var(--slate-500) !important; }
    
    /* Top Bar */
    .topbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 2rem; }
    .logo { font-weight: 700; font-size: 1.25rem; color: var(--slate-800); letter-spacing: -0.02em; }
    .logo span { color: var(--indigo-600); }
    .nav-pill { background: var(--indigo-50); color: var(--indigo-600); border: 1px solid #C7D2FE; border-radius: 999px; padding: 0.4rem 1rem; font-size: 0.8rem; font-weight: 600; }

    /* Hero */
    div.hero h1 { font-size: 2.8rem !important; line-height: 1.1 !important; letter-spacing: -0.03em; margin: 1rem 0 1rem; }
    div.hero h1 em { font-style: normal; color: var(--indigo-600); }
    div.hero p { max-width: 600px; font-size: 1.1rem; line-height: 1.6; }

    /* Modern Stepper */
    .stepper-wrapper { position: relative; display: flex; justify-content: space-between; margin: 2.5rem 0; padding: 0 1rem; }
    .stepper-line { position: absolute; top: 24px; left: 2rem; right: 2rem; height: 2px; background: var(--slate-200); z-index: 1; }
    /* Notice the step backgrounds are now rgba(255,255,255,0.8) to blend with the glass */
    .step { position: relative; z-index: 2; display: flex; flex-direction: column; align-items: center; gap: 0.5rem; background: rgba(255, 255, 255, 0.8); padding: 0 10px; border-radius: 12px;}
    .step-circle { width: 32px; height: 32px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-weight: 600; font-size: 0.9rem; border: 2px solid var(--slate-200); background: #fff; color: var(--slate-500); transition: all 0.3s ease; }
    .step-text { font-size: 0.85rem; font-weight: 600; color: var(--slate-500); text-transform: uppercase; letter-spacing: 0.05em; }
    .step.active .step-circle { border-color: var(--indigo-600); background: var(--indigo-600); color: #fff; box-shadow: 0 0 0 4px var(--indigo-50); }
    .step.active .step-text { color: var(--indigo-600); }
    .step.done .step-circle { border-color: var(--indigo-600); background: var(--indigo-50); color: var(--indigo-600); }
    .step.done .step-text { color: var(--indigo-600); }

    /* Custom Feature Cards */
    .cards-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 1rem; margin: 2rem 0; }
    .feature-card { background: rgba(255, 255, 255, 0.7); border: 1px solid var(--slate-200); border-radius: 16px; padding: 1.5rem; transition: all 0.2s ease; }
    .feature-card:hover { transform: translateY(-2px); box-shadow: 0 10px 15px -3px rgba(0,0,0,0.05); border-color: #CBD5E1; background: rgba(255, 255, 255, 1); }
    .feature-card.active { border-top: 3px solid var(--indigo-600); background: rgba(250, 250, 255, 0.9); }
    .card-header { font-size: 0.75rem; font-weight: 700; color: var(--indigo-600); text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.75rem; }
    .card-big { font-size: 1.1rem; font-weight: 600; color: var(--slate-800); margin-bottom: 0.25rem; }
    .card-sub { font-size: 0.85rem; color: var(--slate-500); }

    /* Streamlit Widget Overrides */
    /* File Uploader */
    [data-testid="stFileUploaderDropzone"] { background-color: rgba(248, 250, 252, 0.8) !important; border: 2px dashed #CBD5E1 !important; border-radius: 16px !important; transition: all 0.2s ease; }
    [data-testid="stFileUploaderDropzone"]:hover { border-color: var(--indigo-600) !important; background-color: var(--indigo-50) !important; }
    
    /* Checkbox */
    [data-baseweb="checkbox"] { margin-top: 0.5rem; }
    [data-baseweb="checkbox"] div { border-radius: 4px !important; }
    
    /* Button */
    .stButton > button { border-radius: 8px !important; font-weight: 600 !important; padding: 0.6rem 1.5rem !important; transition: all 0.2s ease !important; border: 1px solid var(--slate-200) !important; }
    button[kind^="primary"] { background: var(--indigo-600) !important; border-color: var(--indigo-600) !important; color: #fff !important; box-shadow: 0 4px 6px -1px rgba(79, 70, 229, 0.2) !important; }
    button[kind^="primary"]:hover { background: #4338CA !important; transform: translateY(-1px); box-shadow: 0 6px 8px -1px rgba(79, 70, 229, 0.3) !important; }
    button[kind^="primary"]:disabled { background: #E2E8F0 !important; border-color: #E2E8F0 !important; color: #94A3B8 !important; box-shadow: none !important; }

    /* Data Editor / Inputs */
    div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="select"]>div { border-radius: 8px !important; border-color: var(--slate-200) !important; background-color: #fff !important; }
    [data-testid="stExpander"] { border: 1px solid var(--slate-200) !important; border-radius: 12px !important; background: rgba(248, 250, 252, 0.8) !important; }

    /* Status Badges */
    .badge { display: inline-block; background: #FEF3C7; color: #92400E; border-radius: 6px; padding: 0.25rem 0.75rem; font-size: 0.75rem; font-weight: 600; margin-bottom: 1rem; letter-spacing: 0.05em; }
    .issue { border-radius: 8px; padding: 0.75rem 1rem; margin: 0.5rem 0; font-size: 0.9rem; display: flex; align-items: center; gap: 0.5rem; font-weight: 500; }
    .issue.err { background: var(--rose-50); border-left: 4px solid var(--rose-500); color: #9F1239; }
    .issue.warn { background: #FFFBEB; border-left: 4px solid #F59E0B; color: #92400E; }
    .issue.ok { background: var(--emerald-50); border-left: 4px solid var(--emerald-500); color: #065F46; }
    
    .note { background: rgba(238, 242, 255, 0.8); border-radius: 8px; padding: 0.75rem 1rem; color: var(--indigo-600); font-size: 0.9rem; margin: 0.5rem 0 1rem; border: 1px solid #C7D2FE; font-weight: 500; }

    /* Tables */
    table.je { width: 100%; border-collapse: collapse; font-size: 0.95rem; border-radius: 8px; overflow: hidden; margin-top: 1rem; border: 1px solid var(--slate-200); background: #fff;}
    table.je th { background: var(--slate-50); color: var(--slate-800); padding: 0.75rem 1rem; text-align: left; font-weight: 600; border-bottom: 1px solid var(--slate-200); }
    table.je td { padding: 0.75rem 1rem; border-bottom: 1px solid var(--slate-200); color: var(--slate-800); }
    table.je th.num, table.je td.num { text-align: right; font-variant-numeric: tabular-nums; }
    table.je tr.total td { font-weight: 700; background: var(--slate-50); }
    """
    
    final_css = CSS.replace("__BG__", _background())
    st.markdown(f"<style>{final_css}</style>", unsafe_allow_html=True)
    