"""Streamlit entry point for CampusBudget."""

from html import escape

import pandas as pd
import streamlit as st

from app_ui import (
    GROUPS, PALETTE, STYLE, allocation_bar, budget_cards, buffer_chart, display_plot, heading,
    insight, metric_cards, money, section, shadow_chart, spend_chart, spending_donut, spending_groups,
)
from dashboards import regression_dashboard
from optimization import optimize_budget
from phase2 import BUFFERS
from prediction import ACTIVITY_COLUMNS, validate_activity
from web_analysis import (
    BASE_CATEGORIES, CATEGORY_TYPES, NON_PURCHASES, blank_student, calendar_periods,
    clean_transactions, default_rule_table, forecast_student, history_summary,
    month_bounds, normalize_import, read_transaction_csv, sample_student, spending_rules,
)


PAGES = ("Get Started", "Spending History", "Plan Your Month", "Spending Outlook", "Your Budget")
PAGE_ICONS = ("waving_hand", "receipt_long", "calendar_month", "monitoring", "account_balance_wallet")
VISIBLE_ACTIVITY = ("campus_days", "class_days", "commuting_days", "social_events")
EXPENSE_TYPES = {"Fixed": "Fixed bill", "Historical": "From history", "Planned": "One-time expense"}
GENERAL_MONEY_STEP = 50.0
CATEGORY_MONEY_STEP = 5.0
USD = st.column_config.NumberColumn(format="dollar", min_value=0)
ESTIMATE = st.column_config.NumberColumn(format="%.2f")
PERCENT = st.column_config.NumberColumn(format="%.1f%%")


def restart(sample):
    state = st.session_state
    state.student = sample_student() if sample else blank_student()
    state.workspace += 1
    state.page = PAGES[1]


def editor_key(student, name):
    return f"{st.session_state.workspace}_{name}_{student.get(name + '_revision', 0)}"


def save_table(student, name, table):
    student[name] = table.reset_index(drop=True)
    student[name + "_revision"] = student.get(name + "_revision", 0) + 1


def navigate(index):
    st.session_state.page = PAGES[index]


def continue_button(label, page):
    st.button(label, type="primary", on_click=navigate, args=(page,))


def category_picker(label, options, key, *, current=None, allow_empty=False):
    names = sorted(options, key=str.casefold)
    index = names.index(current) if current in names else (None if allow_empty else 0)
    with st.container(key=f"category_picker_{key}"):
        return st.selectbox(label, names, index=index, key=key, placeholder="Choose a category",
                            help="Open the list and type part of a category name to find it.")


def welcome():
    st.html("""
    <div class="cb-hero">
      <div class="cb-kicker">Predict, then decide</div>
      <h1>Make a plan for next month.</h1>
      <p>See what your college schedule could cost, then build a budget around your bills,
      priorities, and savings goals.</p>
    </div>
    """)
    demo, personal = st.columns(2)
    with demo.container(border=True):
        st.subheader("Explore a sample budget")
        st.write("Try the full experience with a simulated student's spending, bills, and campus schedule.")
        st.button("Load Sample Student", type="primary", on_click=restart, args=(True,))
    with personal.container(border=True):
        st.subheader("Build your own budget")
        st.write("Use your own transaction history and schedule to plan how much to spend and save.")
        st.button("Create My Budget", on_click=restart, args=(False,))


def column_mapping(raw, label, suggestions):
    columns = list(raw.columns)
    normalized = {str(col).casefold().replace("_", " ").strip(): col for col in columns}
    match = next((normalized[name] for name in suggestions if name in normalized), columns[0])
    return st.selectbox(label, columns, index=columns.index(match))


def import_history(student):
    with st.expander("Import a bank CSV"):
        key = f"upload_{st.session_state.workspace}"
        file = st.file_uploader("Bank transaction CSV", type="csv", key=key)
        if file is None:
            return
        try:
            raw = read_transaction_csv(file.getvalue())
        except ValueError as error:
            st.error(str(error))
            return
        with st.form(f"{key}_mapping"):
            date = column_mapping(raw, "Date column", ["date", "transaction date", "posted date"])
            description = column_mapping(raw, "Description column", ["description", "merchant", "memo"])
            convention = st.selectbox("Amount convention", ["Purchases are negative",
                                      "Purchases are positive", "Separate debit and credit"])
            amount = column_mapping(raw, "Amount or debit column", ["amount", "amount usd", "debit"])
            credit = column_mapping(raw, "Credit column (separate columns only)", ["credit", "deposit"])
            day_first = st.checkbox("Day comes first in numeric dates")
            imported = st.form_submit_button("Add transactions", type="primary")
        if imported:
            try:
                normalized = normalize_import(raw, date, description, amount, convention, credit, day_first)
            except ValueError as error:
                st.error(str(error))
                return
            save_table(student, "transactions", pd.concat([student["transactions"], normalized], ignore_index=True))
            st.success(f"Added {len(normalized)} transactions. Review the assigned categories below.")


def spending_history(student):
    heading("Spending History", "Import a statement or add purchases by hand. Then check the categories so your forecast reflects what you actually buy.")
    st.caption("Use anonymized statements. Remove account details, names, and other identifiers. "
               "Edits and uploads stay in this session’s server memory. Import each file once.")
    import_history(student)
    transactions = clean_transactions(student["transactions"], [*BASE_CATEGORIES, *student["custom"]])
    totals, monthly, weekly = history_summary(transactions)
    metric_cards([("Ordinary purchases", f"{int(totals.purchases.sum()):,}"),
                  ("Historical spending", money(totals.historical_spending_usd.sum())),
                  ("Needs review", int(transactions.category.eq("Review").sum()))])
    categories = [*BASE_CATEGORIES, *student["custom"]]
    with st.expander("Add a custom category"):
        show_advanced = st.checkbox("Show exam days as a custom predictor")
        with st.form(f"custom_{st.session_state.workspace}"):
            name = st.text_input("Category name", max_chars=60).strip()
            methods = {"Historical frequency average": None,
                       **{column.replace("_", " ").capitalize(): column
                          for column in (*VISIBLE_ACTIVITY, "exam_days") if column != "exam_days" or show_advanced}}
            method = st.selectbox("Forecast method", list(methods))
            add = st.form_submit_button("Add category")
        if add:
            used = {value.casefold() for value in [*categories, *NON_PURCHASES, *ACTIVITY_COLUMNS,
                                                   "Total", "period_start", "period_days"]}
            if not name or name.casefold() in used:
                st.error("Enter a nonempty, unique expense category name.")
            else:
                student["custom"][name] = methods[method]
                student["transactions_revision"] = student.get("transactions_revision", 0) + 1
                st.rerun()
        if student["custom"]:
            st.table(pd.DataFrame([{"Category": category, "Forecast method":
                                    predictor.replace("_", " ").capitalize() if predictor else "Historical frequency"}
                                   for category, predictor in student["custom"].items()]))
    with st.expander("Review and edit transactions", expanded=totals.empty or transactions.category.eq("Review").any()):
        st.caption("Income, transfers, refunds and card repayments are excluded. Resolve purchases marked Review before forecasting.")
        key = editor_key(student, "transactions")
        with st.form(f"form_{key}"):
            edited = st.data_editor(student["transactions"], key=key, num_rows="dynamic", hide_index=True,
                                    column_config={
                                        "date": st.column_config.DateColumn("Date"),
                                        "description": st.column_config.TextColumn("Description"),
                                        "amount_usd": USD,
                                        "category": st.column_config.SelectboxColumn("Classification",
                                                                 options=[*categories, *NON_PURCHASES]),
                                    })
            saved = st.form_submit_button("Save transactions", type="primary")
        if saved:
            try:
                clean = clean_transactions(edited, categories)
            except ValueError as error:
                st.error(str(error))
            else:
                save_table(student, "transactions", clean.assign(date=clean.date.dt.date))
                st.rerun()
    continue_button("Continue to Plan Your Month", 2)
    if totals.empty:
        st.info("Add and classify transactions to see historical spending.")
        return
    left, right = st.columns(2)
    with left:
        section("Spending by category", "See which expenses take up the most of your spending.")
        spend_chart(totals.historical_spending_usd)
    with right:
        section("Spending by month", "Compare the months in your purchase history.")
        spend_chart(monthly.sum(axis=1), monthly=True)
    with st.expander("Spending history details"):
        st.caption("History uses Monday–Sunday calendar weeks. The forecast uses your activity period boundaries.")
        st.dataframe(totals, column_config={"average_purchase_usd": USD, "historical_spending_usd": USD})
        st.dataframe(weekly)
        st.dataframe(monthly)


def expense_fields(student, key):
    entries = list(student["expenses"].itertuples(index=False, name=None))
    entries.extend([(None, "Fixed", None)] * student.get("extra_expense_rows", 0))
    if not entries:
        st.caption("Add rent, regular bills, or one-time costs such as textbooks.")
    rows = []
    names = [*BASE_CATEGORIES, *student["custom"]]
    for index in range(0, len(entries), 2):
        for column, (name, kind, amount) in zip(st.columns(2), entries[index:index + 2]):
            marker = f"{key}_expense_{index}"
            with column.container(border=True):
                category = category_picker("Expense category", names, f"{marker}_name",
                                           current=name, allow_empty=True)
                left, right = st.columns(2)
                mode = left.selectbox("Expense type", list(EXPENSE_TYPES), index=list(EXPENSE_TYPES).index(kind),
                                       format_func=EXPENSE_TYPES.get, key=f"{marker}_type")
                value = right.number_input("Amount ($)", min_value=0.0, step=CATEGORY_MONEY_STEP, format="%.2f",
                                           value=float(amount) if pd.notna(amount) else None,
                                           placeholder="Blank if from history", key=f"{marker}_amount")
                remove = st.checkbox("Remove expense", key=f"{marker}_remove") if name is not None else False
                if category and not remove:
                    rows.append((category, mode, value))
            index += 1
    return pd.DataFrame(rows, columns=["category", "type", "amount_usd"])


def activity_cards(upcoming, key):
    upcoming = upcoming.copy()
    for index, row in upcoming.iterrows():
        start = pd.Timestamp(row.period_start)
        end = start + pd.Timedelta(days=int(row.period_days) - 1)
        dates = f"{start:%b} {start.day} – {end:%b} {end.day}" if start.month != end.month else f"{start:%b} {start.day}–{end.day}"
        with st.container(border=True):
            st.markdown(f"**{dates}** · {row.period_days} days")
            for column, name in zip(st.columns(4), VISIBLE_ACTIVITY):
                label = name.replace("_", " ").capitalize()
                upcoming.at[index, name] = column.number_input(
                    label, min_value=0, max_value=int(row.period_days) if name.endswith("_days") else None,
                    value=int(row[name]), key=f"{key}_{index}_{name}",
                )
    return upcoming


def plan_month(student):
    heading("Plan Your Month", "Add the money you expect to have, the expenses you already know about, and what a typical week looks like.")
    if student.pop("plan_review", False):
        st.info("Your dates changed, so the affected weeks were rebuilt. Review the activity counts, then generate your forecast.")
    key = editor_key(student, "plan")
    form_area = st.empty()
    with form_area.container(), st.form(f"form_{key}"):
        section("Your finances", "Start with funds you have now. Add expected income for the month you’re planning.")
        with st.container(border=True):
            left, middle, right = st.columns(3)
            funds = left.number_input("Available funds ($)", min_value=0.0, value=student["funds"],
                                      step=GENERAL_MONEY_STEP, format="%.2f")
            income = middle.number_input("Expected income ($)", min_value=0.0, value=student["income"],
                                         step=GENERAL_MONEY_STEP, format="%.2f")
            month = right.date_input("Planning month (choose any date)", value=student["month"])
            total = student["funds"] + student["income"]
            st.caption(f"Saved monthly funds · {money(total)}")
        section("Essential and planned expenses", "Enter known bills, estimate recurring expenses from past purchases, and add one-time costs.")
        expenses = expense_fields(student, key)
        add = st.form_submit_button("Add an expense", icon=":material/add:")

        section("Your schedule", "Campus days, classes, commutes, and social events help estimate how often you’ll spend.")
        with st.expander("Start from a typical week"):
            st.caption("Apply a template to one calendar, then adjust breaks or unusually busy weeks.")
            target = st.selectbox("Calendar", ["Forecast month", "Historical"])
            template = student.get("typical", {})
            typical = {name: col.number_input(
                label=name.replace("_", " ").capitalize(), min_value=0,
                max_value=7 if name.endswith("_days") else None, value=template.get(name, 0),
                key=f"{key}_typical_{name}",
            ) for col, name in zip(st.columns(4), VISIBLE_ACTIVITY)}
            fill = st.form_submit_button("Apply typical week", icon=":material/calendar_add_on:")
        with st.expander("Historical weekly activities"):
            st.caption("Match the date range to your spending history. A change of dates rebuilds the affected weeks.")
            history_start = st.date_input("First day of your spending history", value=student["history_start"])
            uses_exams = "exam_days" in student["custom"].values()
            activity_columns = (*VISIBLE_ACTIVITY, "exam_days") if uses_exams else VISIBLE_ACTIVITY
            history = st.data_editor(student["history"], column_order=("period_start", "period_days", *activity_columns),
                                    disabled=["period_start", "period_days"], hide_index=True, key=f"{key}_history",
                                    column_config={name: st.column_config.NumberColumn(
                                        name.replace("_", " ").capitalize(), min_value=0, step=1
                                    ) for name in activity_columns})
        st.subheader("Upcoming weeks")
        upcoming = activity_cards(student["future"], key)
        if uses_exams:
            with st.expander("Exam days for custom categories"):
                for index, row in upcoming.iterrows():
                    upcoming.at[index, "exam_days"] = st.number_input(
                        f"Exam days for week of {row.period_start:%b %d}", min_value=0,
                        max_value=int(row.period_days), value=int(row.exam_days), key=f"{key}_exams_{index}",
                    )
        generate = st.form_submit_button("Generate Spending Forecast", type="primary", icon=":material/monitoring:")

    if not (generate or add or fill):
        return
    start, end = month_bounds(month)
    history_changed = start.date() != student["month"] or history_start != student["history_start"]
    upcoming_changed = start.date() != student["month"]
    if pd.Timestamp(history_start) >= start:
        st.error("Choose a first day of spending history before the planning month.")
        return
    fill_history = fill and target == "Historical"
    fill_upcoming = fill and target == "Forecast month"
    if history_changed or fill_history:
        replacement = calendar_periods(history_start, start, typical if fill_history else None)
        if fill_history and not history_changed:
            replacement["exam_days"] = history["exam_days"].to_numpy()
        history = replacement
    if upcoming_changed or fill_upcoming:
        replacement = calendar_periods(start, end, typical if fill_upcoming else None)
        if fill_upcoming and not upcoming_changed:
            replacement["exam_days"] = upcoming["exam_days"].to_numpy()
        upcoming = replacement
    if generate:
        entered = expenses.loc[expenses["type"].ne("Historical"), "amount_usd"]
        if expenses.category.duplicated().any() or entered.isna().any():
            st.error("Choose each category once and add a dollar amount for every fixed or one-time expense.")
            return
    try:
        validate_activity(history, history_start, start)
        validate_activity(upcoming, start, end)
    except ValueError as error:
        st.error("Check your calendar. " + str(error))
        return
    student.update(funds=funds, income=income, month=start.date(), history_start=history_start,
                   typical=typical, extra_expense_rows=int(add))
    for name, table in (("expenses", expenses), ("history", history), ("future", upcoming)):
        save_table(student, name, table)
    student["plan_revision"] = student.get("plan_revision", 0) + 1
    if generate:
        if history_changed or upcoming_changed:
            student["plan_review"] = True
        else:
            navigate(3)
    form_area.empty()
    st.rerun()


def current_forecast(student):
    try:
        return forecast_student(student)
    except ValueError as error:
        st.warning(str(error))
        return None


def spending_outlook(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Spending Outlook", "See what your month could cost before deciding what to spend and save.", month)
    computed = current_forecast(student)
    if computed is None:
        continue_button("Return to Plan Your Month", 2)
        return
    forecast, models, diagnostics, coefficients, notices = computed
    spending = forecast.set_index("expense_category").predicted_january_expenditure_usd
    predicted = spending.sum()
    funds = student["funds"] + student["income"]
    gap = funds - predicted
    metric_cards([("Available funds", money(funds)), ("Predicted spending", money(predicted)),
                  ("Expected surplus" if gap >= 0 else "Expected shortfall", money(abs(gap)))])
    if gap < -.005:
        message = f"Your expected spending is {money(-gap)} above available funds before setting aside savings."
    elif gap > .005:
        message = f"Your expected spending leaves {money(gap)} available before setting aside savings."
    else:
        message = "Your expected spending uses all available funds before setting aside savings."
    insight(message)
    continue_button("Optimize My Budget", 4)

    section("Where your money may go", "Compare broad spending groups and see which individual expenses drive the forecast.")
    groups = spending_groups(spending)
    with st.container(border=True):
        chart, details = st.columns([1.15, .85])
        with chart:
            display_plot(spending_donut(groups))
        with details:
            st.subheader("Spending groups")
            colors = dict(zip([*GROUPS, "Other"], PALETTE))
            for name, amount in groups.items():
                st.html(f'<div class="cb-legend"><span><i class="cb-dot" style="background:{colors[name]}"></i>'
                        f'{escape(name)}</span><b>{money(amount)}</b></div>')
            largest = spending[spending.gt(0)].nlargest(3)
            if not largest.empty:
                st.markdown("**Largest expenses**")
                for category, amount in largest.items():
                    st.text(f"{category} · {money(amount)}")
            else:
                st.caption("No spending is forecast for the current plan.")
    with st.container(border=True):
        st.subheader("Predicted spending by category")
        spend_chart(spending)

    with st.expander("Detailed Forecast"):
        st.dataframe(forecast.rename(columns={
            "expense_category": "Category", "prediction_method": "Method",
            "historical_average_transaction_cost_usd": "Average cost",
            "predicted_january_purchase_frequency": "Expected purchases",
            "predicted_january_expenditure_usd": "Forecast",
        }).drop(columns="default_locked"), hide_index=True,
            column_config={"Average cost": USD, "Forecast": USD, "Expected purchases": ESTIMATE})
    if notices:
        with st.expander("Forecast notes"):
            for notice in notices:
                st.warning(notice)
    with st.expander("Model Diagnostics"):
        st.caption("Each regression uses one activity to estimate purchases and starts at zero. "
                   "Uncentered R² compares the fit with a zero-purchase baseline.")
        if not models:
            st.info("There are no fitted models for this forecast.")
        else:
            flagged = diagnostics.loc[diagnostics.review_flags.ne(""), "expense_category"].tolist()
            if flagged:
                st.warning("Review statistical flags for " + ", ".join(flagged) + ".")
            category = category_picker("Diagnostic category", models, "diagnostic_category",
                                       current=next(iter(models)))
            entry = diagnostics.loc[diagnostics.expense_category.eq(category)]
            display_plot(regression_dashboard(category, models[category], entry.iloc[0].loocv_mae))
            st.dataframe(entry, hide_index=True)
            st.dataframe(coefficients.loc[coefficients.expense_category.eq(category)].drop(columns="vif"),
                         hide_index=True)
            st.code(models[category].summary().as_text(), language="text")


def swap_priority(student, category, neighbor):
    order = student["order"]
    first, second = order.index(category), order.index(neighbor)
    order[first], order[second] = order[second], order[first]


def save_rule(student, category, field, key):
    student.setdefault("rule_values", {}).setdefault(category, {})[field] = st.session_state[key]


def optimizer_rules(student, forecast):
    defaults = default_rule_table(forecast, student["sample"]).set_index("Category")
    overrides = student.get("rule_values", {})
    with st.expander("Advanced spending preferences"):
        st.caption("Choose a category to edit its limits. A minimum protects that amount of spending. "
                   "Leave an optional limit blank to remove it.")
        name = category_picker("Category to customize", defaults.index,
                               f"rule_category_{st.session_state.workspace}", current=defaults.index[0])
        values = {**defaults.loc[name].to_dict(), **overrides.get(name, {})}
        prefix = f"rule_{st.session_state.workspace}_{name}"
        key = f"{prefix}_lock"
        locked = st.checkbox("Lock spending for this category", value=bool(values["Locked"]), key=key,
                             on_change=save_rule, args=(student, name, "Locked", key))
        fields = (
            ("Locked amount", "Locked spending ($)", "Leave blank to use predicted spending.", locked),
            ("Minimum", "Minimum ($)", "The least you want to spend in this category.", True),
            ("Maximum", "Maximum ($)", "The most you want to spend in this category.", True),
            ("Max cut %", "Maximum cut (%)", "For example, 25% keeps at least 75% of predicted spending.", not locked),
        )
        for col, (field, label, help_text, enabled) in zip(st.columns(4), fields):
            value = values[field]
            key = f"{prefix}_{field}"
            col.number_input(label, min_value=0.0, max_value=100.0 if field == "Max cut %" else None,
                             value=float(value) if pd.notna(value) else None, disabled=not enabled,
                             step=1.0 if field == "Max cut %" else CATEGORY_MONEY_STEP, format="%.2f",
                             placeholder="Optional", help=help_text, key=key, on_change=save_rule,
                             args=(student, name, field, key))
        st.caption("The starting reduction limits are 25% for essential spending and 75% for discretionary spending.")
    for category in defaults.index:
        for field, value in overrides.get(category, {}).items():
            defaults.at[category, field] = value
    return spending_rules(defaults.reset_index(), forecast)


def csv_download(allocations, month):
    safe = allocations.rename(columns={"predicted_january_expenditure_usd": "predicted_spending_usd"})
    safe.insert(0, "forecast_month", month.strftime("%Y-%m"))
    safe["expense_category"] = safe["expense_category"].map(
        lambda name: "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name
    )
    return safe.to_csv(index=False).encode("utf-8")


def flexible_ranking(student, limits):
    order = student["order"]
    order.extend(name for name in limits if name not in order)
    return [name for name in order if name in limits and limits[name].locked is None]


def priority_list(student, ranking):
    section("Spending priorities", "Expenses higher on the list are protected first, within the limits you set.")
    if not ranking:
        st.caption("All categories are locked. Unlock an expense in Advanced spending preferences to rank it.")
        return
    midpoint = (len(ranking) + 1) // 2
    for column, start, stop in zip(st.columns(2), (0, midpoint), (midpoint, len(ranking))):
        with column.container(border=True):
            for index in range(start, stop):
                name = ranking[index]
                label, up, down = st.columns([6, 1.35, 1.35], vertical_alignment="center")
                label.html(f'<div class="cb-rank"><b>{index + 1}</b>{escape(name)}</div>')
                for control, offset, direction in ((up, -1, "up"), (down, 1, "down")):
                    destination = min(len(ranking) - 1, max(0, index + offset))
                    control.button(direction.capitalize(), width="stretch",
                                   key=f"priority_{st.session_state.workspace}_{direction}_{name}",
                                   help=f"Move {name} {direction}", disabled=destination == index,
                                   on_click=swap_priority, args=(student, name, ranking[destination]))


def budget_details(result, month):
    allocation = result.allocations
    section("Recommended monthly budget", "Start with the categories that need the biggest adjustments.")
    reductions = allocation.loc[allocation.dollar_reduction_usd.gt(.005)].nlargest(3, "dollar_reduction_usd")
    if reductions.empty:
        insight("Your current plan can cover the predicted purchases without reducing a category.")
    else:
        savings = [f"{row.expense_category} by {money(row.dollar_reduction_usd)}"
                   for row in reductions.itertuples(index=False)]
        insight("Start by reducing " + ", ".join(savings) + ".")
    cards = allocation.sort_values(["dollar_reduction_usd", "optimized_spending_usd"], ascending=False).head(6)
    budget_cards(cards)
    st.caption("Approximate purchase allowances use your historical average costs. Actual prices may vary.")
    st.download_button("Download My Budget", csv_download(allocation, month), type="primary",
                       icon=":material/download:", file_name=f"campusbudget-{month:%Y-%m}.csv",
                       mime="text/csv", on_click="ignore")
    with st.expander("Detailed budget"):
        display = allocation.assign(reduction_pct=allocation.reduction_fraction * 100).rename(columns={
            "expense_category": "Category", "predicted_january_expenditure_usd": "Forecast",
            "optimized_spending_usd": "Recommended", "dollar_reduction_usd": "Reduction",
            "reduction_pct": "Reduction (%)", "approximate_affordable_purchases": "Estimated purchases",
        })
        st.dataframe(display[["Category", "Forecast", "Recommended", "Reduction", "Reduction (%)",
                              "Estimated purchases"]], hide_index=True,
                     column_config={"Forecast": USD, "Recommended": USD,
                                    "Reduction": st.column_config.NumberColumn(format="dollar"),
                                    "Reduction (%)": PERCENT, "Estimated purchases": ESTIMATE})


def budget_scenarios(scenarios, result):
    section("How much could you save?", "A larger buffer sets more money aside and leaves less room for spending. "
            "A crossed-out scenario cannot cover your current minimums or locked expenses.")
    display_plot(buffer_chart(scenarios))
    with st.expander("Compare buffer amounts"):
        columns = ["buffer_fraction", "spending_cap_usd", "optimized_total_usd", "required_reserve_usd",
                   "feasible", "reason"]
        st.dataframe(scenarios[columns].assign(buffer_fraction=lambda rows: rows.buffer_fraction * 100).rename(columns={
            "buffer_fraction": "Buffer (%)", "spending_cap_usd": "Spending cap", "optimized_total_usd": "Recommended",
            "required_reserve_usd": "Reserve", "feasible": "Feasible", "reason": "Reason",
        }), hide_index=True, column_config={"Spending cap": USD, "Recommended": USD, "Reserve": USD,
                                           "Buffer (%)": PERCENT})
    with st.expander("Advanced Optimization Diagnostics"):
        summary = result.summary
        if result.allocations is not None:
            st.text(f"Budget constraint is {'binding' if summary['budget_binding'] else 'not binding'}.\n"
                    f"Slack: {money(summary['budget_slack_usd'])}\n"
                    f"Weighted reduction objective: {summary['weighted_reduction_objective']:,.2f}\n"
                    f"Local shadow price per extra dollar of spending cap: {summary['budget_shadow_price']:,.2f}")
            st.dataframe(result.allocations[["expense_category", "effective_minimum_usd", "effective_maximum_usd",
                                             "binding_constraints"]], hide_index=True)
        else:
            st.caption("The current constraints have no feasible solution.")
        st.caption("Each buffer is solved separately. Shadow prices apply locally at each feasible spending cap.")
        display_plot(shadow_chart(scenarios))


def your_budget(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Your Budget", "Set aside savings, protect your most important expenses, and see where to adjust.", month)
    computed = current_forecast(student)
    if computed is None:
        continue_button("Return to Plan Your Month", 2)
        return
    forecast = computed[0]
    key = f"budget_{st.session_state.workspace}"
    profile_funds = student["funds"] + student["income"]
    summary_area = st.container()
    with st.container(border=True):
        st.subheader("Savings buffer")
        st.caption("Choose the share of available funds to keep in reserve.")
        buffer = st.slider("Savings buffer (%)", 0, 100, int(student["buffer"]), step=1,
                           format="%d%%", key=f"{key}_buffer")
        student["buffer"] = buffer
        reserve_bar = st.container()
        override = st.checkbox("Use a different amount of available funds",
                               value=student.get("override", False), key=f"{key}_override")
        student["override"] = override
        funds = (st.number_input("Available funds ($)", min_value=0.0, step=GENERAL_MONEY_STEP, format="%.2f",
                                 value=student.get("override_funds", profile_funds), key=f"{key}_funds")
                 if override else profile_funds)
        if override:
            student["override_funds"] = funds
        with reserve_bar:
            allocation_bar(funds * buffer / 100, funds * (1 - buffer / 100))
    recommendations = st.container()
    priorities = st.container()
    limits = optimizer_rules(student, forecast)
    ranking = flexible_ranking(student, limits)
    with priorities:
        priority_list(student, ranking)
    try:
        result = optimize_budget(forecast, funds, buffer / 100, ranking, limits)
        sensitivity = pd.DataFrame(optimize_budget(forecast, funds, scenario, ranking, limits).summary
                                   for scenario in BUFFERS)
        sensitivity = sensitivity.reindex(columns=[*sensitivity.columns, *[
            name for name in ("optimized_total_usd", "budget_shadow_price") if name not in sensitivity
        ]])
    except ValueError as error:
        summary_area.error(str(error))
        return
    summary = result.summary
    feasible = summary["feasible"]
    with summary_area:
        metric_cards([("Available funds", money(funds)),
                      ("Predicted spending", money(summary["predicted_total_usd"])),
                      ("Recommended spending", money(summary["optimized_total_usd"]) if feasible else "—"),
                      ("Projected remaining", money(summary["remaining_funds_usd"]) if feasible else "—"),
                      ("Required reduction", money(max(0, summary["total_reduction_usd"])) if feasible else "—")])
        if feasible:
            st.success("Feasible budget · Your plan covers your limits and keeps your reserve.")
        else:
            st.error(("Infeasible budget. " + summary["reason"]).replace("$", r"\$"))
            if "shortfall" in summary["reason"]:
                st.caption("Try a smaller savings buffer, more available funds, or a lower minimum for an expense you can reduce.")
            else:
                st.caption("Open Advanced spending preferences and check whether the category’s minimum, maximum, "
                           "or locked amount conflicts with another limit.")
    if feasible:
        with recommendations:
            budget_details(result, student["month"])
    budget_scenarios(sensitivity, result)


def main():
    st.set_page_config(page_title="CampusBudget", page_icon=":material/account_balance_wallet:",
                       layout="wide", initial_sidebar_state="expanded")
    st.html(STYLE)
    state = st.session_state
    if "student" not in state:
        state.student, state.workspace = blank_student(), 0
    if state.get("page") not in PAGES:
        state.page = PAGES[0]
    student = state.student
    current = PAGES.index(state.page)
    with st.sidebar:
        st.html('<div class="cb-brand"><span>CB</span> CampusBudget</div>')
        for index, (page, icon) in enumerate(zip(PAGES, PAGE_ICONS)):
            st.button(f"{index + 1:02d} · {page}", icon=f":material/{icon}:",
                      key=f"nav_{index}", type="primary" if current == index else "secondary",
                      width="stretch", on_click=navigate, args=(index,))
        st.divider()
        st.progress((current + 1) / len(PAGES), text=f"Step {current + 1} of {len(PAGES)}")
        st.caption("Simulated sample student" if student["sample"] else "Personal workspace")
        st.caption(pd.Timestamp(student["month"]).strftime("%B %Y"))
    # Separate positions let Streamlit clear the old page before the next forecast finishes.
    scroll = st.empty()
    screens = [st.container(key=f"screen_{index}") if index == current else st.empty()
               for index in range(len(PAGES))]
    if state.get("rendered_screen") != current:
        scroll.html(f"<!-- screen {current} -->" + """<script>
        requestAnimationFrame(() => requestAnimationFrame(() => {
          document.querySelector('[data-testid="stMain"]')?.scrollTo({top: 0});
          document.scrollingElement?.scrollTo({top: 0});
        }));
        </script>""", unsafe_allow_javascript=True)
        state.rendered_screen = current
    with screens[current]:
        if current == 0:
            welcome()
        else:
            pages = (spending_history, plan_month, spending_outlook, your_budget)
            if student["sample"]:
                st.caption("Simulated sample data")
            pages[current - 1](student)


if __name__ == "__main__":
    main()
