"""Streamlit entry point for CampusBudget."""

from html import escape

import pandas as pd
import streamlit as st

from presentation import (
    GROUPS, PALETTE, STYLE, allocation_bar, budget_cards, buffer_chart, display_plot, heading,
    insight, metric_cards, money, section, shadow_chart, spend_chart, spending_donut, spending_groups,
)
from dashboards import regression_dashboard
from optimization import optimize_budget
from phase2 import BUFFERS
from prediction import ACTIVITY_COLUMNS
from hybrid import EXTRA_ACTIVITY, PRIMARY_ACTIVITY, PROFILE_OPTIONS, activity_fields
from monetary_controls import amount_input
from budget_actions import forecast_overrides, recommendations as suggest_actions
from calendar_context import DATA, benchmark, historical_matches, import_activities, merchant_facts
from release_interface import calendar_panel, history_insights, period_context, recommendation_cards
from student_forecasting import (
    BASE_CATEGORIES, CATEGORY_TYPES, NON_PURCHASES, activity_scenarios, blank_student, calendar_periods,
    clean_transactions, configured_rule_table, forecast_student, history_summary, month_bounds,
    normalize_import, read_transaction_csv, sample_student, scenario_budgets, spending_rules, validate_schedule,
)


PAGES = ("Get Started", "Spending History", "Plan Your Month", "Spending Outlook", "Your Budget")
PAGE_ICONS = ("waving_hand", "receipt_long", "calendar_month", "monitoring", "account_balance_wallet")
VISIBLE_ACTIVITY = (*PRIMARY_ACTIVITY, *EXTRA_ACTIVITY[-2:])
ACTIVITY_LABELS = {"independent_days": "Days living independently", "campus_driving_days": "Days driving to campus"}


def activity_label(name):
    return ACTIVITY_LABELS.get(name, name.replace("_", " ").capitalize())
EXPENSE_TYPES = {"Fixed": "Fixed bill", "Historical": "From history", "Planned": "One-time expense"}
USD = st.column_config.NumberColumn(format="dollar", min_value=0)
ESTIMATE = st.column_config.NumberColumn(format="%.2f")
PERCENT = st.column_config.NumberColumn(format="%.1f%%")
SIGNED_USD = st.column_config.NumberColumn(format="dollar")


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
      <div class="cb-kicker">Predict · Optimize · Act</div>
      <h1>Build a budget you can follow.</h1>
      <p>Start with a spending forecast or your own estimates. Set your priorities and savings goal,
      then find practical ways to stay within your budget.</p>
    </div>
    """)
    demo, personal = st.columns(2)
    with demo.container(border=True):
        st.subheader("Explore a sample budget")
        st.write("Try the full experience with a simulated student's spending, bills, and campus schedule.")
        st.button("Load Sample Student", type="primary", on_click=restart, args=(True,))
    with personal.container(border=True):
        st.subheader("Build your own budget")
        st.write("Use a bank CSV or enter your own estimates. Add a calendar if it helps you plan.")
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
            optional = [None,*raw.columns]
            clock = st.selectbox("Transaction time column (optional)",optional)
            location = st.selectbox("Merchant location column (optional)",optional)
            imported = st.form_submit_button("Add transactions", type="primary")
        if imported:
            try:
                normalized = normalize_import(raw, date, description, amount, convention, credit, day_first)
                if clock is not None:
                    normalized["transaction_time"] = raw[clock]
                else:
                    parsed = pd.to_datetime(raw[date],errors="coerce",format="mixed",dayfirst=day_first)
                    normalized["transaction_time"] = parsed.dt.strftime("%H:%M").where(
                        raw[date].str.contains(r"\d:\d{2}",na=False))
                if location is not None:
                    normalized["merchant_location"] = raw[location]
            except ValueError as error:
                st.error(str(error))
                return
            save_table(student, "transactions", pd.concat([student["transactions"], normalized], ignore_index=True))
            st.success(f"Added {len(normalized)} transactions. Review the assigned categories below.")


def spending_history(student):
    heading("Spending History", "Import a statement or add purchases by hand. Then check the categories so your forecast reflects what you actually buy.")
    st.caption("Use anonymized statements. Remove account details, names, and other identifiers. "
               "Edits and uploads stay in this session’s server memory. Import each file once.")
    st.caption("In your bank’s Transactions or Activity menu, choose a date range and export CSV. "
               "Upload one combined file or add monthly files one at a time, then map the columns. "
               "Aim for three months of complete statements for regression, or six for a stronger estimate. "
               "Shorter histories use averages.")
    import_history(student)
    calendar_panel(student, f"history_calendar_{st.session_state.workspace}")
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
                                                   *EXTRA_ACTIVITY, "covered", "Total", "period_start", "period_days"]}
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
                                    column_order=("date","description","amount_usd","category"), column_config={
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
    history_insights(student, transactions, f"historical_insights_{st.session_state.workspace}")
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
    entries = student.setdefault("expense_slots", [
        {"category": name, "type": kind, "amount_usd": float(amount) if pd.notna(amount) else None}
        for name, kind, amount in student["expenses"].itertuples(index=False, name=None)
    ])
    if not entries:
        st.caption("Add rent, regular bills, or one-time costs such as textbooks.")
    rows = []
    names = [*BASE_CATEGORIES, *student["custom"]]
    for index in range(0, len(entries), 2):
        for column, entry in zip(st.columns(2), entries[index:index + 2]):
            marker = f"{key}_expense_{index}"
            with column.container(border=True):
                category = category_picker("Expense category", names, f"{marker}_name",
                                           current=entry["category"], allow_empty=True)
                left, right = st.columns(2)
                mode = left.selectbox("Expense type", list(EXPENSE_TYPES), index=list(EXPENSE_TYPES).index(entry["type"]),
                                       format_func=EXPENSE_TYPES.get, key=f"{marker}_type")
                with right:
                    value = amount_input("Amount ($)", entry, "amount_usd", f"{marker}_amount", optional=True,
                                         disabled=mode == "Historical", help="Enter the exact amount for a fixed or planned expense.")
                remove = st.checkbox("Exclude this expense", value=entry.get("excluded", False), key=f"{marker}_remove")
                entry.update(category=category, type=mode, excluded=remove)
                if category and not remove:
                    rows.append((category, mode, value))
            index += 1
    return pd.DataFrame(rows, columns=["category", "type", "amount_usd"])


def activity_cards(upcoming, key, fields):
    upcoming = upcoming.copy()
    for index, row in upcoming.iterrows():
        start = pd.Timestamp(row.period_start)
        end = start + pd.Timedelta(days=int(row.period_days) - 1)
        dates = f"{start:%b} {start.day} – {end:%b} {end.day}" if start.month != end.month else f"{start:%b} {start.day}–{end.day}"
        with st.container(border=True):
            st.markdown(f"**{dates}** · {row.period_days} days")
            columns = [column for offset in range(0, len(fields), 4)
                       for column in st.columns(len(fields[offset:offset + 4]))]
            for column, name in zip(columns, fields):
                label = activity_label(name)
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
    section("Your lifestyle", "These details suggest relevant expenses and activities. Your own history and expense entries govern the amounts.")
    profile = student.setdefault("profile", {})
    student["student_type"] = st.selectbox("Student profile", ["Campus-based","Commuter"],
        index=1 if student.get("student_type")=="Commuter" else 0, key=f"{key}_student_type")
    for column, (question, choices) in zip(st.columns(3), PROFILE_OPTIONS.items()):
        saved = profile.get(question)
        profile[question] = column.selectbox(question, choices, index=choices.index(saved) if saved in choices else None,
                                             key=f"profile_{st.session_state.workspace}_{question}")
    student["show_driving"] = st.checkbox("Show driving inputs even if I primarily use another method",
                                          value=student.get("show_driving", False), key=f"driving_{st.session_state.workspace}")
    if profile.get("Living arrangement") == "Living with family":
        st.caption("Count independent-living days only when you cover your own household expenses. Keep groceries you pay for in Spending History.")
    if profile.get("Meal plan") in ("Full university meal plan", "Partial meal plan"):
        st.caption("Enter a meal-plan charge as a fixed expense if you pay it this month. Keep dining purchases you pay for separately.")
    if profile.get("Living arrangement") == "On-campus housing":
        st.caption("Include campus housing and laundry you pay for. Enter housing as a fixed expense if you know the bill.")
    if profile.get("Primary transportation") == "Public transportation":
        st.caption("Include transit fares in your history. You can add a custom Transit category for a pass or fare budget.")
    fields = activity_fields(student)
    monetary_key = f"plan_money_{st.session_state.workspace}"
    section("Your finances", "Enter the money you have now and the income you expect this month. Type an exact amount or use the arrows to change it by $50.")
    with st.container(border=True):
        left, right = st.columns(2)
        with left:
            funds = amount_input("Available funds ($)", student, "funds", monetary_key + "_funds")
        with right:
            income = amount_input("Expected income ($)", student, "income", monetary_key + "_income")
        st.caption(f"Total monthly funds · {money(funds + income)}")
    section("Essential and planned expenses", "Enter known bills, use a historical estimate for recurring spending, or add a one-time expense.")
    expenses = expense_fields(student, monetary_key)
    student["expenses"] = expenses
    if st.button("Add an expense", icon=":material/add:"):
        student["expense_slots"].append({"category": None, "type": "Fixed", "amount_usd": None})
        st.rerun()
    calendar_panel(student,f"plan_calendar_{st.session_state.workspace}")
    context=period_context(student)
    if context:
        st.caption("Academic context for the saved month · "+", ".join(f"{phase}: {days} days" for phase,days in context.items()))
    form_area = st.empty()
    with form_area.container(), st.form(f"form_{key}", enter_to_submit=False):
        section("Forecast timing and optional activities", "Use personal historical averages when activity is unavailable. You can also build a budget from your own estimates without bank history.")
        month = st.date_input("Planning month (choose any date)", value=student["month"])
        history_start = st.date_input("First day of your spending history", value=student["history_start"])
        confirm_all = st.checkbox("Confirm complete statement coverage for all displayed historical periods", key=f"{key}_coverage")
        use_activity = st.checkbox("Use historical and upcoming activities for forecasting",
                                   value=student.get("use_activity", student["sample"]),key=f"{key}_activity_enabled")
        apply_events = st.checkbox("Apply uploaded calendar events to compatible activities",
                                   disabled="personal_calendar" not in student,key=f"{key}_apply_events")
        with st.expander("Start from a typical week", expanded=not student["sample"]):
            st.caption("Set a typical schedule once for each calendar. Edit exceptions such as exams, holidays, work shifts, or time with family afterward.")
            target = st.selectbox("Calendar to populate", ["Historical", "Forecast month"])
            template = student.get("typical", {})
            typical = {name: col.number_input(
                label=activity_label(name), min_value=0,
                max_value=7 if name.endswith("_days") else None, value=template.get(name, 0),
                key=f"{key}_typical_{name}",
            ) for col, name in zip(st.columns(len(fields)), fields)}
            fill = st.form_submit_button("Apply typical week", icon=":material/calendar_add_on:")
        with st.expander("Historical weekly activities"):
            st.caption("Mark only periods for which you have complete statements, including any genuine zero-spend weeks. "
                       "Unconfirmed weeks do not train the forecast. Aim for three months, preferably six or more.")
            uses_exams = "exam_days" in student["custom"].values()
            activity_columns = (*fields, "exam_days") if uses_exams else fields
            history = st.data_editor(student["history"], column_order=("period_start", "period_days", "covered", *activity_columns),
                                    disabled=["period_start", "period_days"], hide_index=True, key=f"{key}_history",
                                    column_config={"covered": st.column_config.CheckboxColumn("Statements complete"),
                                                   **{name: st.column_config.NumberColumn(
                                        activity_label(name), min_value=0, step=1
                                    ) for name in activity_columns}})
        with st.expander("Upcoming weeks", expanded=student.get("use_activity",student["sample"])):
            upcoming = activity_cards(student["future"], key, fields)
        if uses_exams:
            with st.expander("Exam days for custom categories"):
                for index, row in upcoming.iterrows():
                    upcoming.at[index, "exam_days"] = st.number_input(
                        f"Exam days for week of {row.period_start:%b %d}", min_value=0,
                        max_value=int(row.period_days), value=int(row.exam_days), key=f"{key}_exams_{index}",
                    )
        generate = st.form_submit_button("Generate Spending Forecast", type="primary", icon=":material/monitoring:")

    if not (generate or fill):
        return
    start, end = month_bounds(month)
    history_changed = start.date() != student["month"] or history_start != student["history_start"]
    upcoming_changed = start.date() != student["month"]
    if pd.Timestamp(history_start) >= start:
        st.error("Choose a first day of spending history before the planning month.")
        return
    fill_history = fill and target == "Historical"
    fill_upcoming = fill and target == "Forecast month"
    if history_changed:
        rebuilt = calendar_periods(history_start, start)
        original = history.set_index(["period_start","period_days"])
        for i,row in rebuilt.iterrows():
            match = (row.period_start,row.period_days)
            if match in original.index:
                rebuilt.loc[i,original.columns] = original.loc[match].to_numpy()
        history = rebuilt
    if confirm_all:
        history["covered"] = True
    if upcoming_changed:
        upcoming = calendar_periods(start, end)
    for frame, fill_selected in ((history, fill_history), (upcoming, fill_upcoming)):
        if fill_selected:
            for name, value in typical.items():
                frame[name] = frame.period_days.clip(upper=value) if name.endswith("_days") else (
                    frame.period_days * value / 7).round().astype(int)
    if apply_events and "personal_calendar" in student:
        history = import_activities(history, student["personal_calendar"])
        upcoming = import_activities(upcoming, student["personal_calendar"])
    if generate:
        entered = expenses.loc[expenses["type"].ne("Historical"), "amount_usd"]
        if expenses.category.duplicated().any() or entered.isna().any():
            st.error("Choose each category once and add a dollar amount for every fixed or one-time expense.")
            return
    try:
        validate_schedule(history, history_start, start)
        validate_schedule(upcoming, start, end)
    except ValueError as error:
        st.error("Check your calendar. " + str(error))
        return
    if upcoming_changed and not (fill_upcoming or apply_events):
        use_activity = False
    student.update(month=start.date(), history_start=history_start, typical=typical, use_activity=use_activity)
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


def current_forecast(student, evidence=None):
    try:
        if student.get("use_activity",student["sample"]):
            return forecast_student(student,evidence)
        inputs={**student}
        prior=student["expenses"]
        cats=student["transactions"].category.unique()
        known=set(prior.category)
        history=[(name,"Historical",None) for name in cats
                 if name in [*BASE_CATEGORIES,*student["custom"]] and name not in known]
        if history:
            inputs["expenses"]=pd.concat([prior,pd.DataFrame(history,columns=prior.columns)],ignore_index=True)
        return forecast_student(inputs,evidence)
    except ValueError as error:
        if str(error).startswith("Add historical purchases"):
            return pd.DataFrame(columns=["expense_category","prediction_method","method_reason",
                "historical_average_transaction_cost_usd","predicted_january_purchase_frequency",
                "predicted_january_expenditure_usd","default_locked"]), {}, pd.DataFrame(),pd.DataFrame(),[]
        st.warning(str(error))
        return None


def override_map(student):
    return student.setdefault("forecast_overrides",{}).setdefault(str(student["month"]),{})


def adjustable_forecast(student, forecast):
    options = [*BASE_CATEGORIES,*student["custom"]]
    return forecast_overrides(forecast,override_map(student),options)


def reset_forecast_edits(values, keys, category=None):
    if category is None:
        values.clear()
    else:
        values.pop(category,None)
    for key in keys:
        if key in st.session_state:
            st.session_state[key]=None


def forecast_editor(student, original):
    with st.expander("Edit forecast amounts",expanded=original.empty):
        st.caption("Type a monthly estimate for any category. Blank keeps the original and zero is a manual estimate. "
                   "A replacement changes that category once, including any known bill.")
        values=override_map(student)
        options=[*BASE_CATEGORIES,*student["custom"]]
        prefix=f"forecast_edit_{st.session_state.workspace}_{student['month']}"
        category=category_picker("Forecast category",options,prefix,current=options[0])
        original_values=original.set_index("expense_category").predicted_january_expenditure_usd
        value=original_values.get(category)
        st.caption(f"Original forecast · {money(value)}" if value is not None else "No original estimate for this category.")
        amount_input("Your monthly estimate ($)",values,category,f"{prefix}_{category}",optional=True)
        one,all_=st.columns(2)
        one.button("Remove this override",key=f"{prefix}_clear",on_click=reset_forecast_edits,
                   args=(values,[f"{prefix}_{category}"],category))
        all_.button("Restore Original Forecast",key=f"{prefix}_restore",on_click=reset_forecast_edits,
                    args=(values,[f"{prefix}_{name}" for name in options]))
        edited={name:amount for name,amount in values.items() if amount is not None}
        if edited:
            st.dataframe(pd.DataFrame([{"Category":name,"Original":original_values.get(name),
                         "Your estimate":amount,"Source":"User override"} for name,amount in edited.items()]),
                         hide_index=True,column_config={"Original":USD,"Your estimate":USD})


def forecast_sensitivity(student, forecast, models, evidence):
    with st.expander("Explore activity scenarios"):
        st.caption("Illustrative scenarios vary planned activity in the selected models. These are not confidence "
                   "or prediction intervals. Bills and historical averages stay the same. Active-week rates "
                   "stay the same when a week still has some activity.")
        if not evidence["activity_specs"]:
            st.info("Your current forecast has no activity-based models. The scenarios have the same spending.")
        key = f"activity_sensitivity_{st.session_state.workspace}"
        adjustment = st.slider("Activity adjustment (%)", 0, 100, 20, step=1, format="%d%%", key=key)
        scenarios = activity_scenarios(forecast, models, evidence, adjustment / 100)
        scenarios = {name:adjustable_forecast(student,table) for name,table in scenarios.items()}
        categories = pd.DataFrame({
            label: rows.set_index("expense_category").predicted_january_expenditure_usd
            for label, rows in scenarios.items()
        })
        totals = categories.sum()
        funds = student["funds"] + student["income"]
        st.dataframe(pd.DataFrame({
            "Scenario": totals.index,
            "Predicted spending": totals.values,
            "Change from base": (totals - totals["Base case"]).values,
            "Surplus or shortfall": (funds - totals).values,
        }), hide_index=True, column_config={
            "Predicted spending": USD, "Change from base": SIGNED_USD, "Surplus or shortfall": SIGNED_USD,
        })
        st.caption("Surplus or shortfall uses plan funds before setting aside savings. Negative amounts indicate shortfalls.")
        st.markdown("**Spending by category**")
        categories["Lower vs. base"] = categories["Lower activity"] - categories["Base case"]
        categories["Higher vs. base"] = categories["Higher activity"] - categories["Base case"]
        st.dataframe(categories.rename_axis("Category").reset_index(), hide_index=True,
                     column_config={column: SIGNED_USD for column in categories})
        if st.checkbox("Evaluate budget under all three scenarios", key=f"{key}_optimizer"):
            st.caption("Uses the savings buffer, priorities, spending limits and any funds override from Your Budget.")
            try:
                budgets = scenario_budgets(student, scenarios)
            except ValueError as error:
                st.error(str(error))
                return
            st.dataframe(pd.DataFrame({
                "Scenario": label,
                "Feasible": result.summary["feasible"],
                "Recommended spending": result.summary.get("optimized_total_usd"),
                "Reserve": result.summary["required_reserve_usd"],
                "Reason": result.summary["reason"],
            } for label, result in budgets.items()), hide_index=True,
                column_config={"Recommended spending": USD, "Reserve": USD})


def spending_outlook(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Spending Outlook", "See what your month could cost before deciding what to spend and save.", month)
    evidence = {}
    computed = current_forecast(student, evidence)
    if computed is None:
        continue_button("Return to Plan Your Month", 2)
        return
    forecast, models, diagnostics, coefficients, notices = computed
    forecast_editor(student,forecast)
    edited=adjustable_forecast(student,forecast)
    if edited.empty:
        st.info("Enter a monthly estimate in Edit forecast amounts to start a budget, or confirm your bank history.")
        return
    spending = edited.set_index("expense_category").predicted_january_expenditure_usd
    predicted = spending.sum()
    funds = student["funds"] + student["income"]
    gap = funds - predicted
    metric_cards([("Available funds", money(funds)), ("Original spending forecast", money(forecast.predicted_january_expenditure_usd.sum()) if not forecast.empty else "—"),
                  ("Your spending forecast", money(predicted)),
                  ("Expected surplus" if gap >= 0 else "Expected shortfall", money(abs(gap)))])
    if gap < -.005:
        message = f"Your expected spending is {money(-gap)} above available funds before setting aside savings."
    elif gap > .005:
        message = f"Your expected spending leaves {money(gap)} available before setting aside savings."
    else:
        message = "Your expected spending uses all available funds before setting aside savings."
    insight(message)
    continue_button("Optimize My Budget", 4)
    if not forecast.empty:
        forecast_sensitivity(student, forecast, models, evidence)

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
        st.caption("Expected purchases can be fractional because they are averages across possible outcomes.")
        sources=forecast.set_index("expense_category").predicted_january_expenditure_usd
        comparison=edited.assign(original_usd=edited.expense_category.map(sources),
            origin=edited.expense_category.map(lambda name:"User override" if override_map(student).get(name) is not None else "Original forecast"))
        st.dataframe(comparison.rename(columns={
            "expense_category": "Category", "prediction_method": "Method",
            "historical_average_transaction_cost_usd": "Average cost",
            "predicted_january_purchase_frequency": "Expected purchases",
            "predicted_january_expenditure_usd": "Your forecast", "original_usd":"Original forecast","origin":"Source",
        }).drop(columns="default_locked"), hide_index=True,
            column_config={"Average cost": USD, "Your forecast": USD, "Original forecast":USD, "Expected purchases": ESTIMATE})
    with st.expander("Overall forecast performance"):
        st.caption("Aggregate variable-spending errors from the earlier simulated comparison. December was previously examined. "
                   "These dollar errors are separate from the individual regressions’ R² values.")
        performance=pd.read_csv(DATA/"forecast_evaluation.csv")
        st.dataframe(performance.rename(columns={"stage":"Evaluation period","method":"Method","mae":"MAE ($)",
                     "rmse":"RMSE ($)","bias":"Bias ($)","benchmark_oos_r2":"Benchmark-relative R²"}),hide_index=True)
    if notices:
        with st.expander("Forecast notes"):
            for notice in notices:
                st.warning(notice)
    if forecast.empty:
        return
    with st.expander("Model Diagnostics"):
        st.caption("Centered R² uses a mean-only baseline. Through-origin models report uncentered R². "
                   "Chronological holdout errors are in purchases per period.")
        category = category_picker("Diagnostic category", forecast.expense_category, "diagnostic_category",
                                   current=next(iter(models), forecast.expense_category.iloc[0]))
        selected = forecast.set_index("expense_category").loc[category]
        st.write(f"**{selected.prediction_method}**. {selected.method_reason}")
        if category in models:
            entry = diagnostics.loc[diagnostics.expense_category.eq(category)]
            display_plot(regression_dashboard(category, models[category]))
            st.dataframe(entry, hide_index=True)
            st.dataframe(coefficients.loc[coefficients.expense_category.eq(category)], hide_index=True)
            st.code(models[category].summary().as_text(), language="text")
        else:
            row = evidence["history_summary"].set_index("expense_category").loc[category]
            metric_cards([("Confirmed historical days", str(int(row.confirmed_days))),
                          ("Historical purchases", str(int(row.observed_purchases))),
                          ("Historical spending", money(row.historical_spending_usd))])
        holdout = evidence["holdout_metrics"]
        if not holdout.empty:
            st.dataframe(holdout.loc[holdout.category.eq(category), ["method", "mae", "rmse"]], hide_index=True)


def swap_priority(student, category, neighbor):
    order = student["order"]
    first, second = order.index(category), order.index(neighbor)
    order[first], order[second] = order[second], order[first]


def save_rule(student, category, field, key):
    student.setdefault("rule_values", {}).setdefault(category, {})[field] = st.session_state[key]


def optimizer_rules(student, forecast):
    defaults = configured_rule_table(forecast, student).set_index("Category")
    with st.expander("Advanced spending preferences"):
        st.caption("Choose a category to edit its limits. A minimum protects that amount of spending. "
                   "Leave an optional limit blank to remove it.")
        name = category_picker("Category to customize", defaults.index,
                               f"rule_category_{st.session_state.workspace}", current=defaults.index[0])
        values = defaults.loc[name].to_dict()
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
            if field == "Max cut %":
                col.number_input(label, min_value=0.0, max_value=100.0, value=float(value) if pd.notna(value) else None,
                                 disabled=not enabled, step=1.0, placeholder="Optional", help=help_text,
                                 key=key, on_change=save_rule, args=(student, name, field, key))
            else:
                with col:
                    amount_input(label, student.setdefault("rule_values", {}).setdefault(name, {}), field, key,
                                 default=float(value) if pd.notna(value) else None, optional=True,
                                 disabled=not enabled, help=help_text)
        st.caption("The starting reduction limits are 25% for essential spending and 75% for discretionary spending.")
    return spending_rules(configured_rule_table(forecast, student), forecast)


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


def budget_details(result, month, original=None):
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
    st.caption("Estimated purchases divide the budget by your historical average cost. Fractions represent "
               "expected averages. Actual prices and purchase counts will vary.")
    st.download_button("Download My Budget", csv_download(allocation, month), type="primary",
                       icon=":material/download:", file_name=f"campusbudget-{month:%Y-%m}.csv",
                       mime="text/csv", on_click="ignore")
    with st.expander("Detailed budget"):
        baseline = original.set_index("expense_category").predicted_january_expenditure_usd if original is not None else pd.Series(dtype=float)
        display = allocation.assign(reduction_pct=allocation.reduction_fraction * 100,
                                    original_usd=allocation.expense_category.map(baseline)).rename(columns={
            "expense_category": "Category", "predicted_january_expenditure_usd": "Forecast",
            "optimized_spending_usd": "Recommended", "dollar_reduction_usd": "Reduction",
            "reduction_pct": "Reduction (%)", "approximate_affordable_purchases": "Estimated purchases","original_usd":"Original forecast",
        })
        st.dataframe(display[["Category", "Original forecast", "Forecast", "Recommended", "Reduction", "Reduction (%)",
                              "Estimated purchases"]], hide_index=True,
                     column_config={"Original forecast":USD,"Forecast": USD, "Recommended": USD,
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
    original = computed[0]
    forecast = adjustable_forecast(student, original)
    if forecast.empty:
        st.info("Enter category estimates or generate a spending forecast before optimizing.")
        continue_button("Enter Forecast Amounts",3)
        return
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
        funds = (amount_input("Available funds ($)", student, "override_funds", f"{key}_funds",
                              default=profile_funds)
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
                      ("Your spending forecast", money(summary["predicted_total_usd"])),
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
            budget_details(result, student["month"], original)
            tx=merchant_facts(clean_transactions(student["transactions"],[*BASE_CATEGORIES,*student["custom"]]))
            tx=tx[tx.date.lt(pd.Timestamp(student["month"]))]
            matches=historical_matches(tx,student.get("personal_calendar",pd.DataFrame()),student["month"])
            benchmarks=benchmark()
            peer=student.get("student_type","All simulated students")
            actions=suggest_actions(result.allocations,tx,matches,benchmarks[benchmarks.profile.eq(peer)],
                                    student["profile"],{name for name,rule in limits.items() if rule.locked is not None})
            recommendation_cards(actions,student)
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
