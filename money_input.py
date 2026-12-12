"""Session-persistent monetary entry using Streamlit's numeric widget."""

import streamlit as st


def commit(values, field, key, optional):
    value = st.session_state[key]
    if value is None and not optional:
        st.session_state[key] = values[field]
    else:
        values[field] = value


def amount_input(label, values, field, key, *, default=None, optional=False, disabled=False, help=None):
    if field not in values:
        values[field] = default if default is not None or optional else 0.0
    if key not in st.session_state:
        value = values[field]
        st.session_state[key] = None if value is None else float(value)
    st.number_input(
        label, key=key, min_value=0.0, max_value=90_071_992_547_409.0,
        value=None, step=50.0, format="%.2f", placeholder="Optional" if optional else "0.00",
        disabled=disabled, help=help, on_change=commit, args=(values, field, key, optional),
    )
    return values[field]
