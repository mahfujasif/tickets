"""Shared widgets; render external and model-authored strings as plain text."""
import streamlit as st
from app.presentation import safe
from resolveai.storage.database import Conflict, Denied, NotFound
from pydantic import ValidationError


def operation(callback, message='Processing request...'):
    try:
        with st.spinner(message):
            return callback()
    except ValidationError:
        st.error('Invalid input. Review the required fields and length limits.')
    except Conflict:
        st.warning('The record changed or an operation is already running. Refresh and review the current state.')
    except (Denied, NotFound):
        st.warning('The requested operation is unavailable or was denied by the application.')
    except Exception:
        st.error('The application service could not complete the request. Check local configuration and retry safely.')
    return None


def status(value):
    label = str(value)
    if label in ('CLOSED', 'RESOLVED', 'OK', 'ALLOW', 'approved', 'consumed'):
        st.success(label)
    elif label in ('FAILED', 'DENY', 'rejected'):
        st.error(label)
    elif label.startswith('AWAITING') or label in ('ESCALATED', 'pending', 'waiting_info', 'waiting_approval', 'REQUIRE_APPROVAL', 'recovery'):
        st.warning(label)
    else:
        st.info(label)


def table(rows):
    if rows:
        st.dataframe(safe(rows), hide_index=True, width='stretch')
    else:
        st.info('No records available.')


def metric_grid(values, columns=3):
    cols = st.columns(columns)
    for idx, (label, value) in enumerate(values.items()):
        cols[idx % columns].metric(label, '—' if value is None else value)
