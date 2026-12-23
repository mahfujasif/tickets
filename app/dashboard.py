"""Streamlit entry point. Opening or navigating the dashboard has no model side effects."""
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import streamlit as st
from app import pages
from app.components import operation
from app.services import DashboardService, configuration

st.set_page_config(page_title='ResolveAI | IT Operations', page_icon='🛡️', layout='wide')
st.title('ResolveAI')
st.caption('IT operations · Synthetic infrastructure · Apexon CP06')
PAGES = {'Operations overview': pages.overview, 'Create incident': pages.create,
         'Incident management': pages.incidents_page, 'Agent timeline': pages.timeline,
         'Approval centre': pages.approvals, 'Knowledge explorer': pages.knowledge,
         'Evaluation analytics': pages.evaluation}
with st.sidebar:
    st.header('ResolveAI')
    page = st.radio('Navigation', list(PAGES), label_visibility='collapsed')
    st.button("Refresh view")
    st.divider()
    st.caption('Synthetic analyst: SYN-analyst')
    st.caption('Synthetic approver: SYN-approver')
    st.caption('Application-level identities only')
config = operation(configuration)
if config:
    settings, mode = config
    st.sidebar.info(f'Backend: {settings.incident_backend.value.upper()}\n\nLLM mode: {mode.upper()}\n\nSimulation: ON')
    live_confirmed = st.sidebar.checkbox('Confirm synthetic live Ollama execution', value=False) if mode == 'live' else False
    if settings.incident_backend.value == 'servicenow' and not st.session_state.get('remote_connected'):
        st.warning('Remote incident access is disconnected. Only designated synthetic records are permitted.')
        if os.environ.get('RESOLVEAI_UI_REMOTE') == '1' and st.button('Connect approved synthetic scope'):
            st.session_state.remote_connected = True
            st.rerun()
    else:
        service = operation(lambda: DashboardService(settings, mode, remote_connected=st.session_state.get('remote_connected',False), live_confirmed=live_confirmed))
        if service:
            operation(lambda: PAGES[page](service), 'Loading page...')
