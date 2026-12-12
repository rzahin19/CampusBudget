"""Exact USD entry with session-persistent values and explicit $50 steppers."""
from decimal import Decimal
import re

import streamlit as st


def parse_amount(raw, optional):
    text = raw.strip()
    if not text and optional:
        return None
    if not re.fullmatch(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{0,2})?|\.[0-9]{1,2}", text):
        raise ValueError("Enter a nonnegative dollar amount with up to two decimal places.")
    value = Decimal(text.replace(",", ""))
    if value > Decimal("90071992547409.00"):
        raise ValueError("Enter a smaller dollar amount.")
    return float(value)


def commit(values, field, key, optional):
    try:
        values[field] = parse_amount(st.session_state[key], optional)
    except ValueError:
        pass  # Keep the last valid value while the user corrects the text.


def increment(values, field, key, direction):
    current = values[field]
    updated = max(Decimal(0), Decimal(str(current or 0)) + 50 * direction)
    values[field] = float(updated)
    st.session_state[key] = f"{updated:.2f}"


def amount_input(label, values, field, key, *, default=None, optional=False, disabled=False, help=None):
    if field not in values:
        values[field] = default
    if key not in st.session_state:
        value = values[field]
        st.session_state[key] = "" if value is None else f"{value:.2f}"
    raw = st.text_input(label, key=key, disabled=disabled, help=help,
                        placeholder="Optional" if optional else "0.00",
                        on_change=commit, args=(values, field, key, optional))
    left, right = st.columns(2)
    left.button("−$50", key=key + "_less", disabled=disabled, width="stretch",
                on_click=increment, args=(values, field, key, -1), help=f"Subtract $50 from {label}")
    right.button("+$50", key=key + "_more", disabled=disabled, width="stretch",
                 on_click=increment, args=(values, field, key, 1), help=f"Add $50 to {label}")
    if not disabled:
        try:
            parse_amount(raw, optional)
        except ValueError as error:
            st.caption(f"{error} The last valid amount is still in use.")
    return values[field]
