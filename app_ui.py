"""Presentation helpers for CampusBudget."""

from html import escape

from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
import streamlit as st

from dashboards import plt


TEAL, NAVY, MUTED, GRID = "#137768", "#142b42", "#506579", "#dbe6ee"
PALETTE = (TEAL, "#3c7da5", "#d09844", "#7867a5", "#8194a2")
DOLLARS = FuncFormatter(lambda value, _: "$" + f"{value:,.0f}")
STYLE = """
<style>
:root { --cb-text: #142b42; --cb-teal: #137768; --cb-muted: #506579;
        --cb-border: #dce6ed; --cb-white: #fff; }
.block-container { max-width: 1560px; padding-top: 3.1rem; padding-inline: clamp(1rem, 3vw, 3rem); }
[data-testid="stMain"] { overflow-anchor: none; }
[data-testid="stSidebar"] { border-right: 1px solid var(--cb-border); }
[data-testid="stSidebar"] [data-testid="stSidebarContent"] { padding-top: .6rem; }
[data-testid="stSidebar"] [data-testid="stButton"] > button { text-align: left; justify-content: flex-start !important; }
[data-testid="stSidebar"] button[kind="secondary"] { background: transparent; border-color: transparent; }
[data-testid="stSidebar"] button[kind="secondary"]:hover { background: #e4edf3; color: var(--cb-text); }
[data-testid="stSidebar"] button[kind="primary"] { background: #d8efea; color: #0b5347; border-color: #b9dbd4; }
button[kind="primary"], button[kind="secondary"], [data-testid="stDownloadButton"] button {
    border-radius: 9px; min-height: 2.65rem; font-weight: 650;
}
[data-testid="stMetric"] { min-width: 0; }
[data-testid="stMetricLabel"] { color: var(--cb-muted); }
[data-testid="stMetricLabel"] p { white-space: normal !important; overflow: visible; text-overflow: clip;
    line-height: 1.25; min-height: 2.5em; }
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"] {
    width: 2rem; min-width: 2rem; padding-inline: .4rem;
}
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"] svg {
    display: none;
}
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"]::after {
    content: ""; display: block; width: .42rem; height: .42rem;
    border: solid currentColor; border-width: 0 .12rem .12rem 0;
    transform: translateY(-.12rem) rotate(45deg);
}
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid="stNumberInputStepUp"]::after {
    transform: translateY(.12rem) rotate(225deg);
}
[class*="st-key-category_picker_"] [data-baseweb="select"] > div {
    border: 1px solid #a5c7c1; background-color: #edf6f3;
}
[class*="st-key-category_picker_"] [data-baseweb="select"]:focus-within > div { border-color: #137768; }
[role="listbox"] [role="option"][aria-selected="true"] {
    background-color: #d8efea; color: #0b5347; font-weight: 700;
}
[data-testid="stMetricValue"] { font-size: clamp(1.32rem, 2.05vw, 2.15rem); font-weight: 690; color: var(--cb-text); }
[data-testid="stMetric"][data-testid] { overflow: visible; }
[data-testid="stVerticalBlockBorderWrapper"] > div { border-radius: 14px; }
[data-testid="stForm"] { border: 0; padding: 0; }
.cb-brand { display: flex; align-items: center; gap: .65rem; color: var(--cb-text);
    font-size: 1.23rem; font-weight: 760; margin: .45rem 0 1.65rem; }
.cb-brand span { display: grid; place-items: center; color: white; background: #176557;
    width: 2rem; height: 2rem; border-radius: 8px; font-size: .85rem; letter-spacing: -.03em; }
.cb-heading { margin: 0 0 .75rem; }
.cb-heading h1 { margin: 0; padding: 0 0 .2rem; letter-spacing: -.035em; font-size: clamp(2rem, 4vw, 3.15rem); }
.cb-heading p { margin: .4rem 0 0; color: var(--cb-muted); max-width: 64ch; }
.cb-kicker { color: #0d6255; font-size: .87rem; font-weight: 720; letter-spacing: .08em; text-transform: uppercase; }
.cb-hero { padding: clamp(1.5rem, 4vw, 3.7rem); background: #e5f2ef; border: 1px solid #c5ded9;
    border-radius: 20px; margin-bottom: .65rem; }
.cb-hero h1 { color: #102e3f; font-size: clamp(2.15rem, 4.5vw, 3.8rem); letter-spacing: -.055em;
    padding: .5rem 0; max-width: 18ch; line-height: 1.06; }
.cb-hero p { color: #335362; max-width: 57ch; font-size: 1.04rem; margin-bottom: 0; }
.cb-section { margin-top: 1.3rem; }
.cb-section h2 { padding: 0; color: var(--cb-text); letter-spacing: -.025em; font-size: 1.5rem; }
.cb-section p { color: var(--cb-muted); margin: .25rem 0 .5rem; }
.cb-insight { background: #edf6f3; border-left: 4px solid #258879; color: #1c403d;
    padding: .88rem 1.05rem; border-radius: 8px; margin: .2rem 0 .45rem; line-height: 1.55; }
.cb-rank { display: flex; align-items: center; gap: .65rem; line-height: 1.25; min-height: 2.65rem;
    font-weight: 630; overflow-wrap: anywhere; }
.cb-rank b { flex: 0 0 1.8rem; height: 1.8rem; display: grid; place-items: center; border-radius: 7px;
    background: #e7f2ef; color: #0c6355; font-size: .83rem; }
.cb-budget-card { padding: .85rem .95rem; border: 1px solid var(--cb-border); border-radius: 12px;
     background: white; min-height: 9.8rem; min-width: 0; }
.cb-budget-card h3 { padding: 0; margin: 0; font-size: 1rem; min-height: 2.2rem; overflow-wrap: anywhere; }
.cb-budget-card .cb-amount { font-size: 1.53rem; font-weight: 740; letter-spacing: -.035em; }
.cb-budget-card p { margin: .15rem 0; color: var(--cb-muted); font-size: .85rem; }
.cb-budget-card .cb-cut { color: #9b471d; font-weight: 670; }
.cb-budget-card .cb-steady { color: #146859; font-weight: 620; }
.cb-allocation { display: flex; overflow: hidden; border-radius: 99px; height: .85rem; background: #e3ebf0; }
.cb-allocation .cap { background: #137768; }
.cb-allocation .save { background: #e4af60; }
.cb-legend { display: flex; justify-content: space-between; gap: .7rem; flex-wrap: wrap;
    color: var(--cb-muted); font-size: .91rem; margin: .55rem 0 .15rem; }
.cb-dot { display: inline-block; width: .68rem; height: .68rem; border-radius: 50%; margin-right: .3rem; }
.cb-dot.cap { background: #137768; } .cb-dot.save { background: #e4af60; }
@media (max-width: 680px) {
    .block-container { padding-top: 2.3rem; }
    .cb-budget-card { min-height: 0; }
}
</style>
"""


def money(value):
    return "$" + f"{value:,.2f}"


def heading(title, description, kicker=None):
    tag = f'<div class="cb-kicker">{escape(kicker)}</div>' if kicker else ""
    st.html(f'<div class="cb-heading">{tag}<h1>{escape(title)}</h1><p>{escape(description)}</p></div>')


def section(title, description):
    st.html(f'<div class="cb-section"><h2>{escape(title)}</h2><p>{escape(description)}</p></div>')


def insight(message):
    st.html(f'<div class="cb-insight">{escape(message)}</div>')


def metric_cards(items):
    for col, (label, value) in zip(st.columns(len(items)), items):
        col.metric(label, value, border=True)


def display_plot(fig):
    st.pyplot(fig, width="stretch")
    plt.close(fig)


def configure_axis(ax, axis):
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis=axis, color=GRID, linewidth=.8)
    ax.tick_params(axis="both", length=0, labelcolor=MUTED, labelsize=12, pad=7)


def spend_chart(values, monthly=False):
    if monthly:
        fig, ax = plt.subplots(figsize=(10, 3.1), layout="constrained")
        ax.bar(values.index, values, color=TEAL, width=.54)
        ax.yaxis.set_major_formatter(DOLLARS)
        configure_axis(ax, "y")
        if len(values) > 7:
            ax.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
    else:
        ordered = values.sort_values(kind="stable")
        height = max(3, .33 * len(ordered) + .7)
        fig, ax = plt.subplots(figsize=(11, height), layout="constrained")
        ax.barh(ordered.index, ordered, height=.58, color=TEAL)
        ax.xaxis.set_major_formatter(DOLLARS)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
        configure_axis(ax, "x")
    display_plot(fig)


GROUPS = {
    "Housing & bills": {"Rent", "Utilities", "Phone and subscriptions"},
    "Food & drink": {"Groceries", "Dining out", "Coffee and snacks"},
    "Transportation": {"Gas", "Rideshare", "Parking", "Travel"},
    "Lifestyle": {"Entertainment", "Shopping", "Personal care", "Laundry"},
}


def spending_groups(values):
    groups = {name: values[values.index.isin(categories)].sum() for name, categories in GROUPS.items()}
    named = set().union(*GROUPS.values())
    groups["Other"] = values[~values.index.isin(named)].sum()
    return {group: amount for group, amount in groups.items() if amount > 0}


def spending_donut(groups):
    fig, ax = plt.subplots(figsize=(6.0, 4.2), layout="constrained")
    color_map = dict(zip([*GROUPS, "Other"], PALETTE))
    total = sum(groups.values())
    if groups:
        ax.pie(list(groups.values()), colors=[color_map[group] for group in groups], startangle=90,
               counterclock=False, wedgeprops={"width": .25, "edgecolor": "white", "linewidth": 2})
    else:
        ax.pie([1], colors=[GRID], wedgeprops={"width": .25})
    ax.text(0, .08, money(total), ha="center", va="center", fontsize=24, weight="bold", color=NAVY)
    ax.text(0, -.18, "Predicted spending", ha="center", va="center", fontsize=11, color=MUTED)
    return fig


def allocation_bar(reserve, cap):
    total = reserve + cap
    pct = 100 * reserve / total if total else 0
    st.html(f"""
    <div class="cb-allocation" role="img" aria-label="{escape(money(cap))} for spending, {escape(money(reserve))} reserved">
      <span class="cap" style="width:{100 - pct if total else 0:.3f}%"></span>
      <span class="save" style="width:{pct:.3f}%"></span>
    </div>
    <div class="cb-legend"><span><i class="cb-dot cap"></i>Spending cap <b>{money(cap)}</b></span>
    <span><i class="cb-dot save"></i>Required reserve <b>{money(reserve)}</b></span></div>
    """)


def buffer_chart(scenarios):
    buffers = scenarios["buffer_fraction"] * 100
    eligible = scenarios["feasible"]
    spending = scenarios["optimized_total_usd"].where(eligible)
    reserve = scenarios["required_reserve_usd"]
    fig, ax = plt.subplots(figsize=(10, 4), layout="constrained")
    ax.bar(buffers, spending, width=3, color=TEAL, label="Recommended spending")
    ax.bar(buffers, reserve, bottom=spending.fillna(0), width=3, color="#e4af60", label="Required reserve")
    if (~eligible).any():
        ax.scatter(buffers[~eligible], scenarios.loc[~eligible, "spending_cap_usd"],
                   marker="x", color="#a14129", s=80, linewidth=2.3, label="Infeasible spending cap")
    ax.set_xticks(list(buffers), [f"{percent:g}%" for percent in buffers])
    ax.set_xlabel("Savings buffer", color=MUTED, fontsize=12)
    ax.yaxis.set_major_formatter(DOLLARS)
    configure_axis(ax, "y")
    ax.legend(frameon=False, ncols=2, fontsize=10, loc="upper center", bbox_to_anchor=(.5, -.19))
    return fig


def shadow_chart(scenarios):
    feasible = scenarios.loc[scenarios["feasible"]]
    fig, ax = plt.subplots(figsize=(9.5, 3.5), layout="constrained")
    ax.scatter(feasible["buffer_fraction"] * 100, feasible["budget_shadow_price"], color=TEAL, s=65)
    buffers = scenarios["buffer_fraction"] * 100
    ax.set_xticks(list(buffers), [f"{percent:g}%" for percent in buffers])
    ax.set_ylabel("Weighted reduction avoided per extra dollar", color=MUTED, fontsize=11)
    configure_axis(ax, "y")
    return fig


def budget_cards(allocations):
    ordered = allocations.sort_values("dollar_reduction_usd", ascending=False, kind="stable")
    for row_start in range(0, len(ordered), 3):
        columns = st.columns(3)
        rows = ordered.iloc[row_start:row_start + 3].itertuples(index=False)
        for col, row in zip(columns, rows):
            cut = row.dollar_reduction_usd
            status, kind = ("Keep forecast", "steady")
            if cut > .005:
                status, kind = f"Reduce by {money(cut)}", "cut"
            elif cut < -.005:
                status = f"Add {money(-cut)}"
            count = row.approximate_affordable_purchases
            allowance = f"About {count:.1f} purchases" if np.isfinite(count) else "Purchase estimate unavailable"
            col.html(f"""
            <div class="cb-budget-card"><h3>{escape(row.expense_category)}</h3>
              <div class="cb-amount">{money(row.optimized_spending_usd)}</div>
              <p>Predicted {money(row.predicted_january_expenditure_usd)}</p>
              <p class="cb-{kind}">{status}</p><p>{allowance}</p>
            </div>
            """)
