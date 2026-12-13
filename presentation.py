"""Presentation helpers for CampusBudget."""

from html import escape

from matplotlib.text import Text
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
import streamlit as st

from dashboards import plt


TEAL, NAVY, MUTED, GRID = "#46B8A5", "#E8EDF2", "#9CAABA", "#2B3642"
BACKGROUND = "#0F141B"
PALETTE = (TEAL, "#82A9D4", "#D9AB70", "#B6A2D3", "#A6BBC9")
DOLLARS = FuncFormatter(lambda value, _: "$" + f"{value:,.0f}")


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
        col.metric(label, value)


def display_plot(fig):
    fig.set_facecolor(BACKGROUND)
    for text in fig.findobj(Text):
        if text.get_color() in ("black", "#000000"):
            text.set_color(NAVY)
    for ax in fig.axes:
        ax.set_facecolor(BACKGROUND)
        ax.tick_params(colors=MUTED)
        for spine in ax.spines.values():
            spine.set_color(GRID)
        if legend := ax.get_legend():
            legend.get_frame().set_facecolor(BACKGROUND)
            legend.get_frame().set_edgecolor(GRID)
            for text in legend.get_texts():
                text.set_color(NAVY)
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
               counterclock=False, wedgeprops={"width": .25, "edgecolor": BACKGROUND, "linewidth": 2})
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
                   marker="x", color="#E1997E", s=80, linewidth=2.3, label="Infeasible spending cap")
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
