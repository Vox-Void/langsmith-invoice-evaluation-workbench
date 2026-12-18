"""Start with python -m streamlit run app.py from the repository root."""

import os
from threading import Thread

import streamlit as st

from invoice_eval.access import require_access
from invoice_eval.evaluation_ui import evaluation, investigation
from invoice_eval.seed_demo import migrate, seed
from invoice_eval.storage import ROOT, connect, database_url
from invoice_eval.views import queue, state
from invoice_eval.worker import serve

st.set_page_config(page_title="Invoice workbench", layout="wide", page_icon=":material/receipt_long:")


@st.cache_resource(show_spinner="Preparing the review queue…")
def initialize(url, mode):
    engine = connect(url)
    local = engine.dialect.name == "sqlite"
    if local:
        migrate()
        seed(engine)
    if mode == "embedded" or (local and not mode):
        Thread(target=serve, args=(engine,), name="invoice-worker", daemon=True).start()
    return engine


def navigate(page):
    state.page = page


url = database_url()
state.authenticated_reviewer = require_access()
engine = initialize(url, os.getenv("WORKER_MODE"))
state.setdefault("page", "queue")
st.html(ROOT / "style.css")
brand, nav, live = st.columns([1.3, 3, 1], vertical_alignment="center")
brand.html("""<div class="brand"><span class="mark">✓</span>Invoice workbench</div>""")
pages = {
    "queue": ("Review queue", "inbox", queue),
    "evaluation": ("Run evaluation", "compare_arrows", evaluation),
    "investigate": ("Investigation", "troubleshoot", investigation),
}
with nav.container(horizontal=True, horizontal_alignment="center", gap="xsmall"):
    for page, (label, icon, _) in pages.items():
        st.button(
            label,
            key="nav_" + page,
            icon=f":material/{icon}:",
            type="primary" if page == state.page else "secondary",
            on_click=navigate,
            args=(page,),
        )
if state.authenticated_reviewer:
    live.button("Sign out", icon=":material/logout:", on_click=st.logout)
    st.caption(f"Shadow mode · Signed in as {state.authenticated_reviewer}")
else:
    live.html('<span class="signal">Shadow mode</span>')
if flash := state.pop("flash", None):
    st.toast(flash, icon=":material/check_circle:")
pages[state.page][2](engine)
st.divider()
st.caption(
    "Synthetic invoices only　 ·　 No payments or automatic clearances　 ·　 "
    + ("SQLite" if engine.dialect.name == "sqlite" else "PostgreSQL")
)
