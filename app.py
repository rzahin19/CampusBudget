"""Streamlit entry point for CampusBudget."""

from html import escape

import pandas as pd
import streamlit as st

from presentation import (
    GROUPS, PALETTE, STYLE, buffer_chart, display_plot, heading,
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
from monthly_planning import allocate_month
from guided_planning import (complete_month_history, effective_cap, protection_floors,
                             spending_goal_inputs, step_weeks)
from student_forecasting import (
    BASE_CATEGORIES, CATEGORY_TYPES, NON_PURCHASES, activity_scenarios, blank_student, calendar_periods,
    clean_transactions, configured_rule_table, forecast_student, history_summary, month_bounds,
    normalize_import, read_transaction_csv, sample_student, spending_rules, validate_schedule,
)


PAGES = ("Get Started", "Spending History", "Monthly Plan", "Spending Outlook", "Spending Goal and Preferences", "Your Budget")
PAGE_ICONS = ("waving_hand", "receipt_long", "calendar_month", "monitoring", "flag", "account_balance_wallet")
GUIDED_TITLES = ("Understand your spending","Plan your upcoming month","Review your spending outlook",
                 "Set your spending goal","Your personalized budget")
VISIBLE_ACTIVITY = (*PRIMARY_ACTIVITY, *EXTRA_ACTIVITY[-2:])
ACTIVITY_LABELS = {"independent_days": "Days living independently", "campus_driving_days": "Days driving to campus"}
ACTIVITY_HELP = {
    "independent_days": "Days you pay your own household costs. May affect groceries, personal care, and laundry.",
    "class_days": "Days with class. May affect coffee, snacks, and dining out.",
    "work_days": "Days with a work shift. May affect coffee, snacks, and dining out if your history supports it.",
    "social_events": "Social outings, including meals out. May affect dining, rideshare, and entertainment.",
    "driving_days": "Days you expect to drive. May affect fuel spending.",
    "campus_driving_days": "Driving days that include a campus trip. May affect parking.",
}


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
    state.guided_complete = False


def editor_key(student, name):
    return f"{st.session_state.workspace}_{name}_{student.get(name + '_revision', 0)}"


def save_table(student, name, table):
    student[name] = table.reset_index(drop=True)
    if name == "transactions":
        student.pop("transaction_draft", None)
    student[name + "_revision"] = student.get(name + "_revision", 0) + 1


def navigate(index, validated=False):
    current = PAGES.index(st.session_state.page)
    if index <= current or (validated and index == current + 1):
        st.session_state.page = PAGES[index]


def continue_button(label, page, reason=None):
    with st.container(horizontal=True):
        if st.session_state.page in PAGES[1:]:
            index = PAGES.index(st.session_state.page)
            st.button("Back",key=f"back_{index}_{page}",on_click=navigate,args=(index-1,))
        st.button(label, type="primary", disabled=reason is not None, on_click=navigate, args=(page, True))
        if reason:
            st.caption(reason)


def category_picker(label, options, key, *, current=None, allow_empty=False):
    names = sorted(options, key=str.casefold)
    index = names.index(current) if current in names else (None if allow_empty else 0)
    with st.container(key=f"category_picker_{key}"):
        return st.selectbox(label, names, index=index, key=key, placeholder="Choose a category",
                            help="Open the list and type part of a category name to find it.")


def welcome():
    st.html("""
    <div class="cb-hero">
      <h1>Understand your spending. Build a budget that works for you.</h1>
      <p>CampusBudget uses your spending history and upcoming plans to estimate your monthly expenses,
      build a budget around your personal priorities, and suggest practical ways to reduce spending.</p>
    </div>
    """)
    for column, (title, description) in zip(st.columns(3, gap="large"), (
        ("Predict", "See what you normally spend and estimate next month from your history, plans, and known costs."),
        ("Optimize", "Set a spending goal, protect essentials, and get a budget shaped by your priorities."),
        ("Act", "Explore practical cuts, compare scenarios, and download your budget."),
    )):
        column.html(f'<section class="cb-stage"><h2>{title}</h2><p>{description}</p></section>')
    with st.container(horizontal=True):
        st.button("Create My Budget", type="primary", on_click=restart, args=(False,))
        st.button("Explore Sample Student", on_click=restart, args=(True,))
    st.caption("The sample uses simulated data and demonstrates the full workflow.")
    st.caption("CampusBudget is an educational prototype. Remove identifying details before uploading bank statements.")
    if st.session_state.workspace:
        st.button("Back to my spending history", on_click=navigate, args=(1, True))


def column_mapping(raw, label, suggestions):
    columns = list(raw.columns)
    normalized = {str(col).casefold().replace("_", " ").strip(): col for col in columns}
    match = next((normalized[name] for name in suggestions if name in normalized), columns[0])
    return st.selectbox(label, columns, index=columns.index(match))


def import_history(student):
    key = f"upload_{st.session_state.workspace}"
    if st.button("Load Sample CSV", key=f"{key}_sample", disabled=not student["transactions"].empty,
                 help="Load simulated purchases into an empty workspace without changing your plan or goals."):
        transactions = sample_student()["transactions"]
        save_table(student, "transactions", transactions)
        student["sample_csv_loaded"] = True
        st.rerun()
    if student.get("sample_csv_loaded"):
        st.caption("Simulated transactions cover July–December 2026. Confirm those dates to use them in a forecast.")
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
    heading("Understand your spending", "Bank records ground your forecast in what you actually spend. You can also enter transactions or start with your own estimates.")
    imports, coverage_panel = st.columns([1.45, 1], gap="large")
    with imports:
        st.subheader("Import bank transactions")
        st.caption("Use anonymized statements. Remove account details, names, and other identifiers. "
                   "Edits and uploads stay in this session’s server memory. Import each file once.")
        import_history(student)
        calendar_panel(student, f"history_calendar_{st.session_state.workspace}", compact=True)
    transactions = clean_transactions(student["transactions"], [*BASE_CATEGORIES, *student["custom"]])
    totals, _, _ = history_summary(transactions)
    categories = [*BASE_CATEGORIES, *student["custom"]]
    with coverage_panel:
        st.subheader("Statement coverage")
        st.caption("Confirm dates only if you have complete records for that range, including any genuine zero-spend days.")
        coverage_key=editor_key(student,"history")+"_dates"
        left, right = st.columns(2)
        draft = student.setdefault("coverage_draft", {})
        first = left.date_input("First fully covered day", value=draft.get("first", student["history_start"]),
                                key=f"{coverage_key}_first")
        last = right.date_input("Last fully covered day", value=draft.get(
            "last", (pd.Timestamp(student["month"]) - pd.Timedelta(days=1)).date()), key=f"{coverage_key}_last")
        draft.update(first=first, last=last)
        date_issue = None
        if first is None or last is None:
            date_issue = "Enter both statement coverage dates."
        elif first > last or last >= student["month"]:
            date_issue = "Choose a covered range that ends before the planning month."
        if date_issue:
            st.caption(date_issue)
        save_coverage = st.button("Confirm these dates", disabled=date_issue is not None)
        if save_coverage:
            end=pd.Timestamp(student["month"])
            cutoff=pd.Timestamp(last)+pd.Timedelta(days=1)
            if pd.Timestamp(first)>=cutoff or cutoff>end:
                st.error("Choose a covered range that ends before the planning month.")
            else:
                covered=step_weeks({},student["history"],first,cutoff)
                covered["covered"]=True
                unconfirmed=step_weeks({},student["history"],cutoff,end) if cutoff<end else None
                if unconfirmed is not None:
                    unconfirmed["covered"]=False
                    covered=pd.concat([covered,unconfirmed],ignore_index=True)
                save_table(student,"history",covered)
                student["history_start"]=first
                st.rerun()
    monthly,purchases=complete_month_history(transactions, student["history"], student["month"])
    if len(monthly):
        metric_cards([("Average monthly spending", money(monthly.sum(axis=1).mean())),
                      ("Complete statement months", str(len(monthly))),
                      ("Included purchases", f"{len(purchases):,}")])
        st.caption(f"Based on {len(monthly)} fully covered statement month(s). Only categorized spending is included.")
        if transactions.category.eq("Review").any():
            st.warning("Review uncategorized transactions before relying on these totals.")
        left,right=st.columns([1.35,1],gap="large")
        with right:
            st.subheader("Average spending by category")
            spend_chart(monthly.mean())
        if len(monthly)>1:
            with left:
                st.subheader("Spending by complete month")
                spend_chart(monthly.sum(axis=1).rename(index=str), monthly=True)
        with st.popover("Average purchase costs and frequency"):
            stats=purchases.groupby("category").amount_usd.agg(["size","mean"])
            stats["Purchases per month"]=stats["size"]/len(monthly)
            st.dataframe(stats[["mean","Purchases per month"]].rename(columns={"mean":"Average purchase"}),
                         column_config={"Average purchase":USD,"Purchases per month":ESTIMATE})
    else:
        st.info("Confirm at least one complete statement month to calculate a comparable monthly average.")
        if not totals.empty:
            st.caption(f"{money(totals.historical_spending_usd.sum())} in categorized transactions entered so far. You can continue with estimates.")
    title, add_category = st.columns([2,1], vertical_alignment="center")
    title.subheader("Transactions")
    with add_category:
        with st.popover("Add a custom category"):
            with st.form(f"custom_{st.session_state.workspace}"):
                name = st.text_input("Category name", max_chars=60).strip()
                methods = {"Historical frequency average": None,
                           **{column.replace("_", " ").capitalize(): column
                              for column in VISIBLE_ACTIVITY}}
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
    st.caption("Income, transfers, refunds and card repayments are excluded. Resolve purchases marked Review before forecasting.")
    key = editor_key(student, "transactions")
    if key not in st.session_state:
        student["transaction_editor_source"] = student.get("transaction_draft", student["transactions"])
    edited = st.data_editor(student["transaction_editor_source"], key=key, num_rows="dynamic", hide_index=True,
                            height=310, column_order=("date","description","amount_usd","category"), column_config={
                                "date": st.column_config.DateColumn("Date"),
                                "description": st.column_config.TextColumn("Description"),
                                "amount_usd": USD,
                                "category": st.column_config.SelectboxColumn("Classification",
                                                         options=[*categories, *NON_PURCHASES]),
                            })
    saved = st.button("Save transactions", type="primary")
    student["transaction_draft"] = edited
    dirty = not edited.equals(student["transactions"])
    draft_error = None
    if dirty:
        try:
            clean_transactions(edited, categories)
        except ValueError as error:
            draft_error = str(error)
            st.warning(draft_error)
    if saved:
        try:
            clean = clean_transactions(edited, categories)
        except ValueError as error:
            st.error(str(error))
        else:
            student.pop("transaction_draft", None)
            save_table(student, "transactions", clean.assign(date=clean.date.dt.date))
            st.rerun()
    if not student["sample"]:
        with st.popover("Enter monthly spending estimates"):
            st.caption("Use your own estimates if you do not have statement history. Enter 0 for a category with no expected spending.")
            name = category_picker("Estimate category", categories, f"history_estimate_category_{st.session_state.workspace}")
            amount_input("Monthly spending estimate ($)", student.setdefault("history_estimates", {}), name,
                         f"history_estimate_{st.session_state.workspace}_{name}", optional=True)
    history_insights(student, transactions, f"historical_insights_{st.session_state.workspace}")
    reason = (draft_error or "Save your transaction edits before continuing.") if dirty else history_issue(student, transactions)
    continue_button("Continue to your monthly plan", 2, reason)


def history_issue(student, transactions):
    if transactions.category.eq("Review").any():
        return "Resolve transactions marked Review in the transaction table."
    purchases = transactions.loc[~transactions.category.isin(NON_PURCHASES)]
    if not purchases.empty:
        covered = student["history"].loc[student["history"].covered.eq(True)]
        for row in covered.itertuples():
            start = pd.Timestamp(row.period_start)
            end = min(start + pd.Timedelta(days=int(row.period_days)), pd.Timestamp(student["month"]))
            if (purchases.date.ge(start) & purchases.date.lt(end)).any():
                return None
        return "Confirm statement coverage that includes at least one purchase."
    if not any(value is not None for value in student.get("history_estimates", {}).values()):
        return "Import transactions or enter at least one monthly spending estimate. A zero estimate is allowed."
    return None


def expense_fields(student, key):
    entries = student.setdefault("expense_slots", [
        {"category": name, "type": kind, "amount_usd": float(amount) if pd.notna(amount) else None}
        for name, kind, amount in student["expenses"].itertuples(index=False, name=None)
    ])
    if not entries:
        st.caption("Add rent, regular bills, or one-time costs such as textbooks.")
    rows = []
    names = [*BASE_CATEGORIES, *student["custom"]]
    for index, entry in enumerate(entries):
        marker = f"{key}_expense_{index}"
        category_control, type_control = st.columns([1.25,1])
        with category_control:
            category = category_picker("Expense category", names, f"{marker}_name",
                                       current=entry["category"], allow_empty=True)
        mode = type_control.selectbox("Expense type", list(EXPENSE_TYPES), index=list(EXPENSE_TYPES).index(entry["type"]),
                                      format_func=EXPENSE_TYPES.get, key=f"{marker}_type")
        amount, selection = st.columns([1.25,1], vertical_alignment="bottom")
        with amount:
            value = amount_input("Amount ($)", entry, "amount_usd", f"{marker}_amount", optional=True,
                                 disabled=mode == "Historical", help="Enter the exact amount for a fixed or planned expense.")
        remove = selection.checkbox("Exclude", value=entry.get("excluded", False), key=f"{marker}_remove",
                                    help="Leave this expense out of your current forecast.")
        entry.update(category=category, type=mode, excluded=remove)
        if category and not remove:
            rows.append((category, mode, value))
        if index + 1 < len(entries):
            st.divider()
    return pd.DataFrame(rows, columns=["category", "type", "amount_usd"])


def plan_month(student):
    heading("Plan your upcoming month", "Choose a month and add known bills or one-time costs. A routine or calendar is optional.")
    st.caption("Use Continue to save the month and activities. Your outlook and budget use the saved plan.")
    key = editor_key(student, "plan")
    profile = student.setdefault("profile", {})
    activities_panel, expenses_panel = st.columns([1.15,1], gap="large")
    activities_panel.subheader("Activities for the whole month")
    with activities_panel:
        with st.popover("Routine and profile (optional)"):
            st.caption("These choices make the activity controls and savings suggestions more relevant.")
            student["student_type"] = st.selectbox("Student profile", ["Campus-based","Commuter"],
                index=1 if student.get("student_type")=="Commuter" else 0, key=f"{key}_student_type")
            for column, (question, choices) in zip(st.columns(3), PROFILE_OPTIONS.items()):
                saved = profile.get(question)
                profile[question] = column.selectbox(question, choices, index=choices.index(saved) if saved in choices else None,
                                                     key=f"profile_{st.session_state.workspace}_{question}")
            student["show_driving"] = st.checkbox("Show driving inputs even if I primarily use another method",
                                                  value=student.get("show_driving", False), key=f"driving_{st.session_state.workspace}")
        fields = activity_fields(student)
        monthly_fields = ("class_days", "social_events", "driving_days", "campus_driving_days", "independent_days") if student["sample"] else fields
        monetary_key = f"plan_money_{st.session_state.workspace}"
    with expenses_panel:
        section("Essential and planned expenses", "Enter known bills, use a historical estimate for recurring spending, or add a one-time expense.")
        add_expense = st.empty()
        expenses = expense_fields(student, monetary_key)
        if add_expense.button("Add an expense", icon=":material/add:"):
            student["expense_slots"].append({"category": None, "type": "Fixed", "amount_usd": None})
            st.rerun()
    with activities_panel:
        calendar_panel(student,f"plan_calendar_{st.session_state.workspace}", compact=True)
        context=period_context(student)
        if context:
            st.caption("Academic context for the saved month · "+", ".join(f"{phase}: {days} days" for phase,days in context.items()))
        draft = student.setdefault("plan_draft", {})
        month = st.date_input("Planning month (choose any date)", value=draft.get("month", student["month"]), key=f"month_{st.session_state.workspace}")
        start, end = month_bounds(month if month is not None else student["month"])
        upcoming_changed = start.date() != student["month"]
        upcoming = calendar_periods(start, end, student.get("typical", {})) if upcoming_changed else student["future"]
        history_start = student["history_start"]
        use_activity = st.checkbox("Use historical and upcoming activities for forecasting",
                                   value=draft.get("use_activity", student.get("use_activity", student["sample"])),key=f"{key}_activity_enabled")
        apply_events = st.checkbox("Apply uploaded calendar events to compatible activities",
                                   value=draft.get("apply_events", False), disabled="personal_calendar" not in student,key=f"{key}_apply_events")
        st.caption("Accept the suggested totals or enter what you expect. The forecast distributes totals across the month.")
        monthly_totals = {}
        saved_totals = draft.get("totals", {}) if draft.get("month_key") == start.date() else {}
        for offset in range(0, len(monthly_fields), 2):
            group = monthly_fields[offset:offset + 2]
            for column, name in zip(st.columns(len(group)), group):
                monthly_totals[name] = column.number_input(
                    activity_label(name), min_value=0, max_value=(end-start).days if name.endswith("_days") else None,
                    value=saved_totals.get(name, min(int(upcoming[name].sum()), (end-start).days)
                                               if name.endswith("_days") else int(upcoming[name].sum())),
                    key=f"{key}_{start.date()}_monthly_{name}", help=ACTIVITY_HELP.get(name),
                )
        with st.popover("Start from a typical week"):
            st.caption("Use this to fill a calendar with a typical schedule. Edit historical exceptions below or adjust the suggested monthly totals after applying.")
            choices = ["Historical", "Forecast month"]
            target = st.selectbox("Calendar to populate", choices, index=choices.index(draft.get("typical_target", choices[0])))
            template = draft.get("typical", student.get("typical", {}))
            typical = {name: col.number_input(
                label=activity_label(name), min_value=0,
                max_value=7 if name.endswith("_days") else None, value=template.get(name, 0),
                key=f"{key}_typical_{name}",help=ACTIVITY_HELP.get(name),
            ) for col, name in zip(st.columns(len(fields)), fields)}
            fill = st.button("Apply typical week", icon=":material/calendar_add_on:")
        with st.popover("Historical weekly activities and coverage"):
            st.caption("Mark only periods for which you have complete statements, including any genuine zero-spend weeks. "
                       "Unconfirmed weeks do not train the forecast. Aim for three months, preferably six or more.")
            activity_columns = fields
            history_key = f"{key}_history"
            if history_key not in st.session_state:
                student["history_editor_source"] = draft.get("history", student["history"])
            history = st.data_editor(student["history_editor_source"], column_order=("period_start", "period_days", "covered", *activity_columns),
                                    disabled=["period_start", "period_days"], hide_index=True, key=f"{key}_history",
                                    column_config={"covered": st.column_config.CheckboxColumn("Statements complete"),
                                                   **{name: st.column_config.NumberColumn(
                                        activity_label(name), min_value=0, step=1, help=ACTIVITY_HELP.get(name)
                                    ) for name in activity_columns}})
        draft.update(month=month, month_key=start.date(), totals=monthly_totals, history=history,
                     use_activity=use_activity, apply_events=apply_events, typical=typical, typical_target=target)
        problem = plan_issue(student, month, history, expenses, monthly_totals, use_activity)
        fill_history = fill and target == "Historical"
        fill_upcoming = fill and target == "Forecast month"
        try:
            prepared = prepare_plan(student, month, history, upcoming, monthly_totals,
                                    typical, fill_history, fill_upcoming, apply_events)
        except ValueError as error:
            problem = problem or str(error)
            prepared = None
        actions = st.container(horizontal=True)
        with actions:
            st.button("Back", on_click=navigate, args=(1,))
            generate = st.button("Continue to your spending outlook", type="primary", disabled=problem is not None)
            if problem:
                st.caption(problem)
    if prepared is None or not (generate or fill):
        return
    start, history_start, history, upcoming = prepared
    if fill_upcoming:
        student["use_typical_upcoming"]=True
    student.update(month=start.date(), history_start=history_start, typical=typical, use_activity=use_activity)
    for name, table in (("expenses", expenses), ("history", history), ("future", upcoming)):
        save_table(student, name, table)
    student["plan_revision"] = student.get("plan_revision", 0) + 1
    student.pop("plan_draft", None)
    if generate:
        navigate(3, True)
    st.rerun()


def prepare_plan(student, month, history, upcoming, totals, typical, fill_history, fill_upcoming, apply_events):
    if month is None:
        raise ValueError("Select the month you want to plan.")
    start, end = month_bounds(month)
    history_start = student["history_start"]
    if pd.Timestamp(history_start) >= start:
        if history.covered.any():
            raise ValueError("Choose a planning month after the first covered statement day.")
        history_start = (start - pd.offsets.MonthBegin(3)).date()
    if start.date() != student["month"] or history_start != student["history_start"]:
        history = step_weeks({}, history, history_start, start)
    history, upcoming = history.copy(), upcoming.copy()
    for frame, fill_selected in ((history, fill_history), (upcoming, fill_upcoming)):
        if fill_selected:
            for name, value in typical.items():
                if value is None:
                    raise ValueError(f"Enter a typical weekly value for {activity_label(name)}.")
                frame[name] = frame.period_days.clip(upper=value) if name.endswith("_days") else (
                    frame.period_days * value / 7).round().astype(int)
    if not fill_upcoming:
        upcoming = allocate_month(upcoming, {name: amount for name, amount in totals.items() if amount is not None})
    if apply_events and "personal_calendar" in student:
        history = import_activities(history, student["personal_calendar"])
        upcoming = import_activities(upcoming, student["personal_calendar"])
    validate_schedule(history, history_start, start)
    validate_schedule(upcoming, start, end)
    planned = {**student, "history": history, "month": start.date()}
    transactions = clean_transactions(student["transactions"], [*BASE_CATEGORIES, *student["custom"]])
    if issue := history_issue(planned, transactions):
        raise ValueError(issue)
    return start, history_start, history, upcoming


def plan_issue(student, month, history, expenses, monthly_totals, use_activity):
    if month is None:
        return "Select the month you want to plan."
    start, _ = month_bounds(month)
    if history.covered.any() and pd.Timestamp(student["history_start"]) >= start:
        return "Choose a planning month after the first covered statement day."
    for row in student["expense_slots"]:
        if not row.get("excluded") and row["category"] is None:
            return "Choose a category for each expense you added, or exclude the unused row."
        if not row.get("excluded") and row["type"] != "Historical" and row["amount_usd"] is None:
            return f"Enter an amount for {row['category']}, including 0 if applicable."
    if expenses.category.duplicated().any():
        return "Use each expense category only once."
    if expenses["type"].eq("Historical").any() and not history.covered.any():
        return "Confirm statement coverage for expenses based on history, or enter their amounts."
    if use_activity:
        missing = [activity_label(name) for name, amount in monthly_totals.items() if amount is None]
        if missing:
            return "Enter a monthly estimate, including 0 if appropriate, for " + ", ".join(missing) + "."
    campus, driving = monthly_totals.get("campus_driving_days"), monthly_totals.get("driving_days")
    if campus is not None and driving is not None and campus > driving:
        return "Days driving to campus cannot exceed total driving days."
    return None


def fitted_forecast(student, evidence=None):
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


def current_forecast(student, evidence=None):
    computed = fitted_forecast(student, evidence)
    if computed is None:
        return None
    forecast, *details = computed
    missing = {name: value for name, value in student.get("history_estimates", {}).items()
               if name not in set(forecast.expense_category) and value is not None}
    if missing:
        forecast = forecast_overrides(forecast, missing, missing)
    return (forecast, *details)


def override_map(student):
    return student.setdefault("forecast_overrides",{}).setdefault(str(student["month"]),{})


def adjustable_forecast(student, forecast):
    options = [*BASE_CATEGORIES,*student["custom"]]
    return forecast_overrides(forecast,override_map(student),options)


def observed_months(student):
    transactions=clean_transactions(student["transactions"], [*BASE_CATEGORIES,*student["custom"]])
    return complete_month_history(transactions,student["history"],student["month"])[0]


def reset_forecast_edits(values, keys, category=None):
    if category is None:
        values.clear()
    else:
        values.pop(category,None)
    for key in keys:
        if key in st.session_state:
            st.session_state[key]=None


def forecast_editor(student, original):
    st.subheader("Edit a forecast")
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
    st.subheader("What if my month goes differently?")
    controls, results = st.columns([1, 1.65], gap="large")
    with controls:
        st.caption("Compare the plan as entered with less or more activity. For example, 20% changes a planned 5 driving days "
                   "to 4 or 6 in the scenario calculation. These are illustrations, without estimated confidence levels.")
        inputs=sorted({field for spec in evidence["activity_specs"].values() for field in spec.predictors})
        if inputs:
            st.caption("Activity varied: "+", ".join(activity_label(x).lower() for x in inputs)+".")
        if not evidence["activity_specs"]:
            st.info("Your current forecast has no activity-based models. The scenarios have the same spending.")
        key = f"activity_sensitivity_{st.session_state.workspace}"
        adjustment = st.slider("Change planned activity up and down by", 0, 100, 20, step=1, format="%d%%", key=key)
        st.button("Show base activity only",key=f"{key}_base",on_click=st.session_state.__setitem__,args=(key,0))
        st.caption("Fixed expenses, manual estimates, and historical averages stay the same. Activity rates can also stay the same "
                   "when a week still contains activity. Your manual overrides stay in place in every scenario.")
    scenarios = activity_scenarios(forecast, models, evidence, adjustment / 100)
    scenarios = {name:adjustable_forecast(student,table) for name,table in scenarios.items()}
    categories = pd.DataFrame({
        label: rows.set_index("expense_category").predicted_january_expenditure_usd
        for label, rows in scenarios.items()
    })
    totals = categories.sum()
    values={
        "Scenario": totals.index,
        "Predicted spending": totals.values,
        "Change from base": (totals - totals["Base case"]).values,
    }
    if student.get("finance_enabled",False):
        values["Funds before savings minus forecast"]=(student["funds"]+student["income"]-totals).values
    with results:
        st.dataframe(pd.DataFrame(values),hide_index=True,column_config={
            name:SIGNED_USD for name in values if name!="Scenario"})
        categories["Lower vs. base"] = categories["Lower activity"] - categories["Base case"]
        categories["Higher vs. base"] = categories["Higher activity"] - categories["Base case"]
        affected=categories.loc[categories[["Lower vs. base","Higher vs. base"]].abs().max(axis=1).gt(.005)]
        if not affected.empty:
            st.dataframe(affected.rename_axis("Affected category").reset_index(), hide_index=True,
                         column_config={column: SIGNED_USD for column in affected})
    if st.checkbox("Evaluate budget under all three scenarios", key=f"{key}_optimizer"):
        st.caption("Each scenario uses the saved spending target and preferences. If you haven't set a target, it uses the base forecast.")
        try:
            cap=budget_cap(student,totals["Base case"])
            budgets={}
            for name,table in scenarios.items():
                limits=goal_rules(student,table)
                budgets[name]=optimize_budget(table,cap,0,flexible_ranking(student,limits),limits)
        except ValueError as error:
            st.error(str(error))
            return
        st.dataframe(pd.DataFrame({
            "Scenario": label,
            "Feasible": result.summary["feasible"],
            "Recommended spending": result.summary.get("optimized_total_usd"),
            "Reason": result.summary["reason"],
        } for label, result in budgets.items()), hide_index=True,
            column_config={"Recommended spending": USD})


def spending_outlook(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Review your spending outlook", "See what is likely to change, then adjust any category you know will cost more or less.", month)
    evidence = {}
    computed = current_forecast(student, evidence)
    if computed is None:
        continue_button("Continue to your spending goal", 4, "Fix the forecast issue before continuing.")
        return
    forecast, models, diagnostics, coefficients, notices = computed
    headline, breakdown = st.container(), st.container()
    forecast_table, editor = st.columns([1.85,1], gap="large")
    with editor:
        forecast_editor(student,forecast)
    edited=adjustable_forecast(student,forecast)
    if edited.empty:
        forecast_table.info("Enter a monthly estimate to start a budget, or confirm your bank history.")
        continue_button("Continue to your spending goal", 4, "Generate a forecast or enter an estimate first.")
        return
    spending = edited.set_index("expense_category").predicted_january_expenditure_usd
    predicted = spending.sum()
    monthly=observed_months(student)
    actual=monthly.mean()
    historical=actual.sum() if len(monthly) else None
    delta=predicted-historical if historical is not None else None
    label=f"{delta:+,.2f} USD" if delta is not None else "—"
    if historical:
        label+=f" ({delta/historical:+.1%})"
    with headline:
        metric_cards([("Historical monthly average", money(historical) if historical is not None else "—"),
                      ("Projected spending", money(predicted)),("Change from history",label)])
        if historical is None:
            st.caption("A historical comparison needs at least one fully covered statement month.")
    comparison=pd.concat([actual.rename("Historical monthly average"),spending.rename("Projected spending")],axis=1)
    if len(monthly):
        comparison=comparison.fillna(0)
        difference=comparison["Projected spending"]-comparison["Historical monthly average"]
        biggest=difference.loc[difference.abs().gt(.005)].abs().nlargest(3)
    with breakdown:
        chart, notes = st.columns([1.85,1], gap="large")
        with chart:
            st.subheader("Historical versus projected spending" if len(monthly) else "Projected spending")
            series = comparison[["Historical monthly average", "Projected spending"]] if len(monthly) else comparison[["Projected spending"]]
            largest = series.max(axis=1).nlargest(6).index
            st.bar_chart(series.loc[largest].fillna(0), horizontal=True, stack=False, height=280)
        with notes:
            st.subheader("Main changes")
            if len(monthly) and len(biggest):
                for category in biggest.index:
                    amount = difference[category]
                    st.markdown(f"**{escape(category)}** · {money(abs(amount))} {'higher' if amount>0 else 'lower'}")
            elif not len(monthly):
                st.caption("Confirm a statement month to compare this forecast with actual spending.")
            else:
                st.caption("The forecast is in line with your historical monthly spending.")
    kinds=edited.set_index("expense_category").prediction_method
    comparison["Estimate source"]=comparison.index.map(kinds).fillna("No forecast")
    overrides=override_map(student)
    changed=comparison.index.map(lambda name:overrides.get(name) is not None)
    comparison.loc[changed,"Estimate source"]="Your estimate"
    comparison["Estimate source"]=comparison["Estimate source"].map(
        lambda name: next((label for prefix, label in (
            ("OLS", "Activity-based regression"), ("Activity-adjusted", "Historical activity rate"),
            ("Historical", "Based on your spending history"), ("Fixed", "Known monthly expense"),
            ("Planned", "Planned expense"),
        ) if name.startswith(prefix)), name))
    forecast_table.subheader("Forecast by category")
    forecast_table.dataframe(comparison.rename_axis("Category").reset_index(),hide_index=True,height=325,
                             column_config={"Historical monthly average":USD,"Projected spending":USD})
    if kinds.str.startswith(("Fixed","Planned")).any():
        st.caption("Known bills and one-time expenses use this month's amounts. They can differ from what appeared in historical statements.")
    continue_button("Continue to your spending goal", 4)
    if not forecast.empty and "activity_specs" in evidence:
        forecast_sensitivity(student, forecast, models, evidence)

    with st.expander("Forecast breakdown and validation"):
        groups = spending_groups(spending)
        group_tab, detail_tab, performance_tab = st.tabs(["Spending groups", "Forecast details", "Validation results"])
        with group_tab:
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
            st.subheader("Predicted spending by category")
            spend_chart(spending)

        with detail_tab:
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
        with performance_tab:
            st.caption("Aggregate variable-spending errors from the earlier simulated comparison. December was previously examined. "
                       "These dollar errors are separate from the individual regressions’ R² values.")
            performance=pd.read_csv(DATA/"forecast_evaluation.csv")
            st.dataframe(performance.rename(columns={"stage":"Evaluation period","method":"Method","mae":"MAE ($)",
                         "rmse":"RMSE ($)","bias":"Bias ($)","benchmark_oos_r2":"Benchmark-relative R²"}),hide_index=True)
    if notices:
        with st.expander("Forecast notes"):
            for notice in notices:
                st.warning(notice)
    if forecast.empty or "history_summary" not in evidence:
        return
    with st.expander("Model diagnostics", expanded=False):
        st.caption("Centered R² uses a mean-only baseline. Through-origin models report uncentered R². "
                   "Chronological holdout errors are in purchases per period.")
        other=forecast.loc[~forecast.expense_category.isin(models),"expense_category"].tolist()
        st.caption("Choose a fitted regression to see its plots and statistics, or check how another category is estimated.")
        available=list(models)+other
        category=st.selectbox("Diagnostic category",available,key=f"diagnostic_category_{st.session_state.workspace}")
        selected = forecast.set_index("expense_category").loc[category]
        st.write(f"**{selected.prediction_method}**. {selected.method_reason}")
        if category in models:
            entry = diagnostics.loc[diagnostics.expense_category.eq(category)]
            display_plot(regression_dashboard(category, models[category], dark=True))
            st.dataframe(entry, hide_index=True)
            st.dataframe(coefficients.loc[coefficients.expense_category.eq(category)], hide_index=True)
            st.code(models[category].summary().as_text(), language="text")
        else:
            rows = evidence["history_summary"].set_index("expense_category")
            if category in rows.index:
                row = rows.loc[category]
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
    with st.expander("Advanced preferences"):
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
    return goal_rules(student,forecast)


def goal_rules(student,forecast):
    rules=configured_rule_table(forecast,student)
    protected=rules.Category.isin(student.get("protected_categories",[]))
    rules.loc[protected,"Locked"]=True
    return spending_rules(rules,forecast)


def goal_record(student):
    return student.setdefault("monthly_goals",{}).setdefault(str(student["month"]),{})


def budget_cap(student, projected):
    goal=goal_record(student).get("target")
    return effective_cap(projected if goal is None else goal,student.get("finance_enabled",False),
                         student["funds"]+student["income"],student["buffer"]/100)


def set_demo_goal(student):
    sample=sample_student()
    for field in ("funds","income","buffer"):
        student[field]=sample[field]
    workspace=st.session_state.workspace
    st.session_state[f"plan_money_{workspace}_funds"]=student["funds"]
    st.session_state[f"plan_money_{workspace}_income"]=student["income"]
    st.session_state[f"budget_{workspace}_buffer"]=student["buffer"]
    student["finance_enabled"]=True
    st.session_state[f"goal_finance_{workspace}"]=True
    goal_record(student)["target"]=(student["funds"]+student["income"])*(1-student["buffer"]/100)
    student["goal_revision"]=student.get("goal_revision",0)+1


def spending_goal(student):
    heading("Set your spending goal","Choose how much you want to spend, then tell us what to protect.")
    computed=current_forecast(student)
    if computed is None:
        continue_button("Return to your monthly plan",2)
        return
    forecast=adjustable_forecast(student,computed[0])
    if forecast.empty:
        st.info("Add a forecast or a manually entered estimate before choosing a goal.")
        st.button("Back to spending outlook",on_click=navigate,args=(3,))
        return
    projected=forecast.predicted_january_expenditure_usd.sum()
    observed=observed_months(student)
    metric_cards([("Historical monthly average",money(observed.sum(axis=1).mean()) if len(observed) else "—"),
                  ("Projected spending",money(projected))])
    key=f"goal_{st.session_state.workspace}_{student['month']}_{projected:.6f}_{student.get('goal_revision',0)}"
    inputs, summary = st.columns([1.85,1],gap="large")
    with inputs:
        st.subheader("How much would you like to spend?")
        st.caption("Enter a target or edit either reduction. All three fields update together.")
        target=spending_goal_inputs(goal_record(student),key,projected)
    with summary:
        reduction = None if target is None else max(0, projected-target)
        st.metric("Required reduction", "—" if reduction is None else money(reduction))
        if reduction is not None and projected:
            st.caption(f"{reduction/projected:.1%} of projected spending")
    if student["sample"]:
        st.button("Use the sample funds and 15% buffer",on_click=set_demo_goal,args=(student,),
                  help="Load the original sample funds and income, then set the target from its 15% savings buffer.")
    with summary.popover("Optional income and savings"):
        st.caption("Add available money and income if you also want the budget to respect your savings goal.")
        student["finance_enabled"]=st.checkbox("Also limit spending by my available money",value=student.get("finance_enabled",False),
                                               key=f"goal_finance_{st.session_state.workspace}")
        left,right=st.columns(2)
        funds_key=f"plan_money_{st.session_state.workspace}"
        with left:
            funds=amount_input("Available funds ($)",student,"funds",funds_key+"_funds",disabled=not student["finance_enabled"])
        with right:
            income=amount_input("Expected income ($)",student,"income",funds_key+"_income",disabled=not student["finance_enabled"])
        student["buffer"]=st.slider("Savings buffer (%)",0,100,int(student["buffer"]),step=1,
                                    key=f"budget_{st.session_state.workspace}_buffer",disabled=not student["finance_enabled"])
        if student["finance_enabled"] and target is not None:
            finance_cap=(funds+income)*(1-student["buffer"]/100)
            st.caption((f"After savings you have {money(finance_cap)} for spending. "
                        f"The budget uses the lower of that and your {money(target)} target.").replace("$",r"\$"))
    options=forecast.expense_category.tolist()
    protected=student.get("protected_categories",[])
    chosen=st.multiselect("Protect these categories at their planned or locked amounts",options,
                          default=[name for name in protected if name in options],
                          key=f"goal_protected_{st.session_state.workspace}_{'|'.join(options)}")
    student["protected_categories"]=[name for name in protected if name not in options]+chosen
    limits=optimizer_rules(student,forecast)
    ranking = flexible_ranking(student, limits)
    priority_list(student, ranking)
    problem = "Enter a monthly spending target or a desired reduction. A zero target is allowed." if target is None else None
    if problem is None:
        try:
            result = optimize_budget(forecast, budget_cap(student, projected), 0, ranking, limits)
        except ValueError as error:
            problem = str(error)
        else:
            if not result.summary["feasible"]:
                problem = result.summary["reason"] + " Adjust your target or review Advanced preferences."
                problem = problem.replace("$", r"\$")
    continue_button("Generate my budget", 5, problem)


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
        with column:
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
    header, download = st.columns([2,1], vertical_alignment="center")
    header.subheader("Recommended monthly budget")
    download.download_button("Download My Budget", csv_download(allocation, month), type="primary",
                       icon=":material/download:", file_name=f"campusbudget-{month:%Y-%m}.csv",
                       mime="text/csv", on_click="ignore")
    chart, details = st.columns([1.05,1], gap="large")
    with chart:
        st.subheader("Spending allocation")
        plot = allocation.set_index("expense_category")[["predicted_january_expenditure_usd", "optimized_spending_usd"]]
        plot = plot.rename(columns={"predicted_january_expenditure_usd":"Forecast","optimized_spending_usd":"Recommended"})
        leading = plot.Forecast.nlargest(8).index
        st.bar_chart(plot.loc[leading], horizontal=True, stack=False, height=330)
    with details:
        st.subheader("Category breakdown")
        baseline = original.set_index("expense_category").predicted_january_expenditure_usd if original is not None else pd.Series(dtype=float)
        display = allocation.assign(reduction_pct=allocation.reduction_fraction * 100,
                                    original_usd=allocation.expense_category.map(baseline)).rename(columns={
            "expense_category": "Category", "predicted_january_expenditure_usd": "Forecast",
            "optimized_spending_usd": "Recommended", "dollar_reduction_usd": "Reduction",
            "reduction_pct": "Reduction (%)", "approximate_affordable_purchases": "Estimated purchases","original_usd":"Original forecast",
        })
        st.dataframe(display[["Category", "Recommended", "Reduction", "Forecast", "Original forecast", "Reduction (%)",
                              "Estimated purchases"]], hide_index=True, height=330,
                     column_config={"Original forecast":USD,"Forecast": USD, "Recommended": USD,
                                    "Reduction": st.column_config.NumberColumn(format="dollar"),
                                    "Reduction (%)": PERCENT, "Estimated purchases": ESTIMATE})

    reductions = allocation.loc[allocation.dollar_reduction_usd.gt(.005)].nlargest(3, "dollar_reduction_usd")
    if reductions.empty:
        insight("Your current plan can cover the predicted purchases without reducing a category.")
    else:
        savings = [f"{row.expense_category} by {money(row.dollar_reduction_usd)}"
                   for row in reductions.itertuples(index=False)]
        insight("Start by reducing " + ", ".join(savings) + ".")


def budget_scenarios(scenarios, result):
    if scenarios is not None:
        with st.expander("Compare savings buffers"):
            st.caption("Each case keeps your spending goal. The cap is the lower of your target and available money after savings.")
            scenarios=scenarios.reindex(columns=list(dict.fromkeys([*scenarios.columns,"optimized_total_usd","budget_shadow_price"])))
            display_plot(buffer_chart(scenarios))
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
        if scenarios is not None:
            st.caption("Each buffer is solved separately. Shadow prices apply locally at each feasible spending cap.")
            display_plot(shadow_chart(scenarios))


def your_budget(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Your personalized budget", "See what to spend and where you could cut to reach your goal.", month)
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
    projected=forecast.predicted_january_expenditure_usd.sum()
    target=goal_record(student).get("target")
    if target is None:
        st.info("Enter a spending target before generating a budget.")
        continue_button("Return to spending goal", 4)
        return
    cap=budget_cap(student,projected)
    finance_enabled=student.get("finance_enabled",False)
    funds=student["funds"]+student["income"]
    buffer=student["buffer"]/100
    limits=goal_rules(student,forecast)
    ranking=flexible_ranking(student,limits)
    with st.container(horizontal=True):
        st.button("Back to spending goal",on_click=navigate,args=(4,))
    try:
        result=optimize_budget(forecast,cap,0,ranking,limits)
    except ValueError as error:
        st.error(str(error))
        return
    summary=result.summary
    feasible=summary["feasible"]
    if feasible and not st.session_state.get("guided_complete",False):
        st.session_state.guided_complete=True
        st.rerun()
    cards=[("Original forecast",money(original.predicted_january_expenditure_usd.sum()) if not original.empty else "—")]
    if not original.equals(forecast):
        cards.append(("Your adjusted forecast",money(projected)))
    cards.extend([("Spending target",money(target)),
                  ("Recommended spending",money(summary["optimized_total_usd"]) if feasible else "—"),
                  ("Expected reduction",money(max(0,summary["total_reduction_usd"])) if feasible else "—")])
    metric_cards(cards)
    if finance_enabled:
        st.caption((f"Available funds {money(funds)} · Planned savings {money(funds*buffer)} "
                    f"· Effective spending cap {money(cap)}").replace("$",r"\$"))
    if feasible:
        budget_details(result,student["month"],original)
        tx=merchant_facts(clean_transactions(student["transactions"],[*BASE_CATEGORIES,*student["custom"]]))
        tx=tx[tx.date.lt(pd.Timestamp(student["month"]))]
        matches=historical_matches(tx,student.get("personal_calendar",pd.DataFrame()),student["month"])
        peers=benchmark()
        profile=student.get("student_type","All simulated students")
        recommendation_cards(suggest_actions(result.allocations,tx,matches,peers[peers.profile.eq(profile)],
                                    student["profile"],{name for name,rule in limits.items() if rule.locked is not None}),student)
    else:
        st.warning(("This goal is not achievable. "+summary["reason"]).replace("$",r"\$"))
        floor=summary.get("minimum_feasible_spending_usd")
        if floor is not None:
            st.write((f"Lowest achievable spending is {money(floor)}. That is {money(max(0,floor-cap))} "
                      "above the effective spending cap.").replace("$",r"\$"))
            with st.expander("What is preventing a lower budget?",expanded=True):
                st.caption("These amounts come from protected spending, minimums, and limits on how much you are willing to cut.")
                st.dataframe(pd.DataFrame(protection_floors(forecast,limits)),hide_index=True,
                             column_config={"Required spending":USD})
        else:
            st.caption("The named limits conflict with each other. Review them in Advanced preferences before trying again.")
    with st.expander("What if I change my spending target?"):
        st.caption("These alternatives keep your priorities, restrictions, and any savings buffer. Your saved goal stays in place.")
        floor = summary.get("minimum_feasible_spending_usd")
        if floor is not None:
            st.text(f"Lowest achievable spending: {money(floor)}")
        alternatives = {}
        rows=[]
        for amount in sorted({max(0,target-50),target,target+50}):
            alternative=effective_cap(amount,finance_enabled,funds,buffer)
            scenario=optimize_budget(forecast,alternative,0,ranking,limits)
            outcome=scenario.summary
            if scenario.allocations is not None:
                alternatives[money(amount)] = scenario.allocations
            rows.append({"Target":amount,"Effective cap":alternative,"Possible":outcome["feasible"],
                         "Budget":outcome.get("optimized_total_usd"),"Reduction":outcome.get("total_reduction_usd"),
                         "Reason":outcome["reason"]})
        st.dataframe(pd.DataFrame(rows),hide_index=True,column_config={name:USD for name in ("Target","Effective cap","Budget","Reduction")})
        if alternatives:
            category_amounts = pd.concat({
                label: allocation.set_index("expense_category").optimized_spending_usd
                for label, allocation in alternatives.items()
            }, axis=1)
            st.dataframe(category_amounts.rename_axis("Category").reset_index(), hide_index=True,
                         column_config={label: USD for label in alternatives})
    if finance_enabled:
        sensitivity=[]
        for level in BUFFERS:
            alternative=effective_cap(target,True,funds,level)
            outcome=optimize_budget(forecast,alternative,0,ranking,limits).summary
            sensitivity.append({**outcome,"buffer_fraction":level,"required_reserve_usd":funds*level})
        budget_scenarios(pd.DataFrame(sensitivity),result)
    else:
        budget_scenarios(None,result)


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
        completed=state.get("guided_complete",False)
        for index, (page, icon) in enumerate(zip(PAGES[1:], PAGE_ICONS[1:]), start=1) if completed else ():
            st.button(f"{index:02d} · {page}", icon=f":material/{icon}:",
                      key=f"nav_{index}", type="primary" if current == index else "secondary",
                      width="stretch", disabled=index > current, on_click=navigate, args=(index,))
        if completed and current < 5:
            st.caption("Use Continue to validate each step as you move forward.")
        st.divider()
        if current and not completed:
            st.progress(current / len(GUIDED_TITLES), text=f"Step {current} of 5 · {GUIDED_TITLES[current-1]}")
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
            pages = (spending_history, plan_month, spending_outlook, spending_goal, your_budget)
            if student["sample"]:
                st.caption("Simulated sample data")
            pages[current - 1](student)


if __name__ == "__main__":
    main()
