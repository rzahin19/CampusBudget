"""Present the solved budget and its constraints in Streamlit."""

import pandas as pd
import streamlit as st

from presentation import metric_cards, money


def equation_number(value):
    """Keep sub-cent precision visible when it affects an equation."""
    return f"{value:,.8f}".rstrip("0").rstrip(".").replace(",", "{,}")


def optimization_statistics(result, limits, target, financial_cap):
    summary = result.summary
    rows = result.allocations.copy()
    rows["Decision variable"] = [f"x{i}" for i in range(1, len(rows) + 1)]
    cap = summary["spending_cap_usd"]

    metric_cards([
        ("Optimal budget", money(summary["optimized_total_usd"])),
        ("Minimum feasible spending", money(summary["minimum_feasible_spending_usd"])),
        ("Effective spending cap", money(cap)),
    ])
    st.caption("Minimum feasible spending is the sum of category lower bounds. The optimal budget uses your priorities and spending goal.")

    st.subheader("Decision variables")
    st.latex(r"x_i = \text{recommended spending in dollars for category } i")
    st.caption("The Optimal solution table maps each variable to its spending category.")

    st.subheader("Objective function")
    st.latex(r"\min_{x}\ Z(x)=\sum_i w_i(p_i-x_i)")
    st.caption("p is projected spending. w is the priority weight. Locked categories have zero weight.")
    terms = [
        rf"{row.priority_weight}\bigl({equation_number(row.predicted_january_expenditure_usd)}-x_{{{i}}}\bigr)"
        for i, row in enumerate(rows.itertuples(index=False), 1) if row.priority_weight
    ]
    lines = [" + ".join(terms[i:i + 3]) for i in range(0, len(terms), 3)] or ["0"]
    st.latex(r"\begin{aligned}\min_x\ Z(x)&=" + r"\\&\quad+ ".join(lines) + r"\end{aligned}")

    st.subheader("Constraints")
    st.latex(rf"\sum_{{i=1}}^{{{len(rows)}}}x_i \le {equation_number(cap)}, \qquad 0\le \ell_i\le x_i\le u_i")
    if financial_cap is None:
        st.caption(f"Spending target {money(target)}. No optional cash reserve cap is active.")
    else:
        cap_source = ("Both caps are equal." if target == financial_cap
                      else "The spending target sets the effective cap." if target < financial_cap
                      else "The cash reserve sets the effective cap.")
        st.caption(f"Spending target {money(target)}. Cash reserve cap {money(financial_cap)}. {cap_source}")
        st.latex(rf"\min\bigl({equation_number(target)},\,{equation_number(financial_cap)}\bigr)"
                 rf"={equation_number(cap)}")

    restrictions = []
    for i, row in enumerate(rows.itertuples(index=False), 1):
        rule = limits[row.expense_category]
        rate = rule.max_reduction
        restrictions.append({
            "Category": row.expense_category, "Variable": f"x{i}",
            "Minimum": rule.minimum, "Maximum": rule.maximum,
            "Maximum cut": None if rate is None else f"{rate:.2%}",
            "Floor from maximum cut": None if rate is None else row.predicted_january_expenditure_usd * (1 - rate),
            "Locked amount": rule.locked,
        })
    st.caption("A dash means the restriction is unset. The lower and upper bounds in the solution table combine all applicable restrictions.")
    dollars = st.column_config.NumberColumn(format="dollar")
    table_height = min(720, 36 + 35 * len(rows))
    st.dataframe(pd.DataFrame(restrictions), hide_index=True, height=table_height,
                 column_config={name: dollars for name in ("Minimum", "Maximum", "Floor from maximum cut", "Locked amount")})

    st.subheader("Optimal solution")
    columns = {
        "expense_category": "Category", "Decision variable": "Variable",
        "predicted_january_expenditure_usd": "Projected spending", "priority_weight": "Priority weight",
        "effective_minimum_usd": "Lower bound", "effective_maximum_usd": "Upper bound",
        "optimized_spending_usd": "Optimal allocation", "dollar_reduction_usd": "Recommended reduction",
        "binding_constraints": "Binding restriction",
    }
    st.dataframe(rows[list(columns)].rename(columns=columns), hide_index=True, height=table_height, column_config={
        name: dollars for name in ("Projected spending", "Lower bound", "Upper bound",
                                   "Optimal allocation", "Recommended reduction")
    })
    st.latex(rf"Z(x^*)={equation_number(summary['weighted_reduction_objective'])}")
    st.caption("Objective value in weighted dollars of reduction.")

    st.subheader("Solver and sensitivity")
    shadow = summary["budget_shadow_price"]
    metric_cards([
        ("SciPy HiGHS status", f"Optimal ({summary['solver_status']})"),
        ("Spending cap binding", "Yes" if summary["budget_binding"] else "No"),
        ("Shadow price", f"{shadow:,.2f}"),
    ])
    st.caption(f"At the current solution, an extra dollar of effective cap avoids {shadow:,.2f} "
               "weighted dollars of reduction for a small change while the same restrictions bind.")
