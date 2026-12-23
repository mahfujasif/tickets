"""Session state contains only presentation selections and idempotent submission IDs."""
import streamlit as st
from resolveai.models.domain import new_id


def submission_id():
    if 'submission_id' not in st.session_state:
        st.session_state.submission_id = new_id()
    return st.session_state.submission_id


def new_submission():
    st.session_state.submission_id = new_id()
    st.session_state.pop('created_ticket', None)


def select_ticket(incidents, key):
    if not incidents:
        st.info('No incidents available.')
        return None
    by_id = {i.id: i for i in incidents}
    from app.presentation import safe
    selected = st.selectbox('Incident', list(by_id), format_func=lambda i: f'{by_id[i].number} · {safe(by_id[i].title)}', key=key)
    return by_id[selected]
