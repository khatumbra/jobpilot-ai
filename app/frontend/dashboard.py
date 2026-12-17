"""Streamlit entry point: `streamlit run app/frontend/dashboard.py`."""
from __future__ import annotations

import sys
from pathlib import Path

# Make `import app...` work however Streamlit is launched.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="JobPilot AI", page_icon="🧭", layout="wide")

PAGES = [
    ("home", "Dashboard", "📊"),
    ("resume", "My Resume", "📄"),
    ("search", "Job Search", "🔎"),
    ("match", "AI Job Match", "🎯"),
    ("materials", "Application Materials", "📝"),
    ("apply", "Apply Assistant", "✅"),
    ("tracker", "Application Tracker", "🗂️"),
    ("workflow", "Agent Workflow", "🔁"),
    ("settings", "Settings", "⚙️"),
]
views = Path(__file__).parent / "views"
navigation = st.navigation(
    [st.Page(views / f"{file}.py", title=title, icon=icon, default=file == "home") for file, title, icon in PAGES]
)
st.sidebar.caption("JobPilot AI - you approve everything before it is sent.")
try:  # make a silent fallback from the AI to offline templates visible
    from app.frontend.components.widgets import client

    _llm = client().get("/settings")["llm"]
    if _llm.get("last_error"):
        st.sidebar.warning(_llm["last_error"])
except Exception:  # noqa: BLE001 - the pages themselves report an unreachable API
    pass
navigation.run()
