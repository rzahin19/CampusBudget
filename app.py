"""Streamlit entry point for CampusBudget."""

from contextlib import nullcontext
from hashlib import sha256

import pandas as pd
import streamlit as st
from streamlit_sortables import sort_items

from presentation import (
    buffer_chart, display_plot, heading,
    metric_cards, money, section, shadow_chart, spend_chart,
)
from visual_styles import STYLE
from dashboard_layout import LAYOUT
from dashboards import regression_dashboard
from optimization import optimize_budget
from phase2 import BUFFERS
from prediction import ACTIVITY_COLUMNS
from hybrid import EXTRA_ACTIVITY, PAIRS, PRIMARY_ACTIVITY, PROFILE_OPTIONS, activity_fields
from monetary_controls import amount_input
from budget_actions import forecast_overrides, recommendations as suggest_actions
from calendar_context import DATA, benchmark, historical_matches, import_activities, merchant_facts
from release_interface import benchmark_statistics, calendar_panel, history_insights, period_context, recommendation_cards
from monthly_planning import allocate_month, suggested_activities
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
    with st.container(horizontal=True, horizontal_alignment="center"):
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
      <p>Forecast your spending, set a budget, and find practical ways to cut costs.</p>
    </div>
    """)
    for column, (title, description) in zip(st.columns(3, gap="large"), (
        ("Predict", "Estimate next month’s spending."),
        ("Optimize", "Set a goal and protect essentials."),
        ("Act", "Find practical cuts and download your budget."),
    )):
        column.html(f'<section class="cb-stage"><h2>{title}</h2><p>{description}</p></section>')
    with st.container(horizontal=True):
        st.button("Create My Budget", type="primary", on_click=restart, args=(False,))
        st.button("Explore Sample Student", on_click=restart, args=(True,))
    st.caption("Educational prototype. The sample is simulated. Anonymize statements before uploading.")
    if st.session_state.workspace:
        st.button("Back to my spending history", on_click=navigate, args=(1, True))


def column_mapping(raw, label, suggestions):
    columns = list(raw.columns)
    normalized = {str(col).casefold().replace("_", " ").strip(): col for col in columns}
    match = next((normalized[name] for name in suggestions if name in normalized), columns[0])
    return st.selectbox(label, columns, index=columns.index(match))


def import_history(student, *, inline=False):
    key = f"upload_{st.session_state.workspace}"
    if st.button("Load Sample CSV", key=f"{key}_sample", disabled=not student["transactions"].empty,
                 help="Load simulated purchases into an empty workspace without changing your plan or goals."):
        transactions = sample_student()["transactions"]
        save_table(student, "transactions", transactions)
        student["sample_csv_loaded"] = True
        st.rerun()
    if student.get("sample_csv_loaded"):
        st.caption("Simulated transactions cover July–December 2026. Confirm those dates to use them in a forecast.")
    with (nullcontext() if inline else st.popover("Import bank history")):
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
    heading("Understand your spending", "Import transactions or enter estimates.")
    transactions = clean_transactions(student["transactions"], [*BASE_CATEGORIES, *student["custom"]])
    totals, _, _ = history_summary(transactions)
    categories = [*BASE_CATEGORIES, *student["custom"]]
    monthly,purchases=complete_month_history(transactions, student["history"], student["month"])
    if len(monthly):
        metric_cards([("Average monthly spending", money(monthly.sum(axis=1).mean())),
                      ("Complete statement months", str(len(monthly))),
                      ("Included purchases", f"{len(purchases):,}")])
        if transactions.category.eq("Review").any():
            st.warning("Review uncategorized transactions before relying on these totals.")
        left,right=st.columns(2,gap="large")
        with right:
            st.subheader("Average spending by category")
            st.bar_chart(monthly.mean(), horizontal=True, height=320)
        with left:
            st.subheader("Spending by complete month")
            st.bar_chart(monthly.sum(axis=1).rename(index=str), height=320)
        with st.popover("Purchase habits"):
            stats=purchases.groupby("category").amount_usd.agg(["size","mean"])
            stats["Purchases per month"]=stats["size"]/len(monthly)
            st.dataframe(stats[["mean","Purchases per month"]].rename(columns={"mean":"Average purchase"}),
                         column_config={"Average purchase":USD,"Purchases per month":ESTIMATE})
    else:
        st.info("Confirm at least one complete statement month to calculate a comparable monthly average.")
        if not totals.empty:
            st.caption(f"{money(totals.historical_spending_usd.sum())} in categorized transactions entered so far. You can continue with estimates.")
    if transactions.empty:
        imports, coverage_panel = st.columns(2, gap="large")
    else:
        with st.popover("Manage spending data"):
            imports, coverage_panel = st.columns(2, gap="large")
    with imports:
        st.caption("Anonymize statements before uploading. Data stays in this session.")
        import_history(student, inline=not transactions.empty)
        if transactions.empty:
            calendar_panel(student, f"history_calendar_{st.session_state.workspace}", compact=True)
    if not transactions.empty:
        calendar_panel(student, f"history_calendar_{st.session_state.workspace}", compact=True)
    with coverage_panel:
        st.subheader("Statement coverage")
        st.caption("Choose the dates your statements cover.")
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
    with st.expander("Review and edit transactions", expanded=transactions.category.eq("Review").any()):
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
        st.caption("Resolve rows marked Review. Income, transfers, refunds and repayments are excluded.")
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
    history_insights(student, transactions)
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
        {"category": name, "type": kind, "amount_usd": amount, "excluded": False}
        for name, kind, amount in student["expenses"].itertuples(index=False, name=None)
    ])
    version = student.get("expense_editor_revision", 0)
    editor_key = f"{key}_bills_{version}"
    columns = ("category", "amount_usd", "type", "excluded")
    if editor_key not in st.session_state:
        student["expense_editor_source"] = pd.DataFrame(entries, columns=columns).astype(
            {"category": "string", "amount_usd": "float64", "type": "string", "excluded": "bool"})
    editor = st.data_editor(student["expense_editor_source"], key=editor_key, hide_index=True,
        column_config={"category": st.column_config.SelectboxColumn("Expense", options=[*BASE_CATEGORIES, *student["custom"]]),
                       "amount_usd": USD,
                       "type": st.column_config.SelectboxColumn("Treatment", options=list(EXPENSE_TYPES),
                                                               format_func=EXPENSE_TYPES.get, required=True),
                       "excluded": st.column_config.CheckboxColumn("Exclude")})
    student["expense_slots"] = editor.astype(object).where(editor.notna(), None).to_dict("records")
    if st.button("Add an expense"):
        student["expense_slots"].append({"category": None, "type": "Fixed", "amount_usd": None, "excluded": False})
        student["expense_editor_revision"] = version + 1
        st.rerun()
    return editor.loc[~editor.excluded & editor.category.notna(), ["category", "type", "amount_usd"]]


def plan_month(student):
    heading("Plan your upcoming month", "Keep your usual routine or tell us what’s changing.")
    key = editor_key(student, "plan")
    profile = student["profile"]
    draft = student.setdefault("plan_draft", {})
    saved = student.setdefault("monthly_plans", {})
    _, month_control, _ = st.columns([1, 1.3, 1])
    with month_control:
        month = st.date_input("Planning month (choose any date)", value=draft.get("month", student["month"]),
                              key=f"month_{st.session_state.workspace}")
    start, end = month_bounds(month if month is not None else student["month"])
    month_key = str(start.date())
    settings = saved.setdefault(month_key, {})
    activities = st.container()
    bills = st.container()
    with activities:
        st.subheader("Upcoming activities")
        use_activity = st.checkbox("Use my routine and upcoming plans to refine the forecast",
                                   value=settings.get("use_activity", student.get("use_activity", student["sample"])),
                                   key=f"{key}_{month_key}_activity")
    with st.container(horizontal=True):
        with st.popover("Activity estimates and history"):
            routine_tab, recorded_tab, estimates_tab = st.tabs(
                ["Usual routine", "Past activities", "How estimates were made"])
        calendar_tab = st.popover("Connect your calendar (CSV upload)")
    with routine_tab:
        for label, choices in PROFILE_OPTIONS.items():
            previous = profile.get(label)
            profile[label] = st.selectbox(label, choices, index=choices.index(previous) if previous in choices else None,
                                          key=f"profile_{st.session_state.workspace}_{label}")
        student["student_type"] = ("Commuter" if profile.get("Living arrangement") == "Living with family"
                                   else "Campus-based")
        student["show_driving"] = st.checkbox("I sometimes drive, even if it isn’t my main transport",
                                             value=student.get("show_driving", False), key=f"driving_{key}")
        driving_fields = "driving_days" in activity_fields(student)
        if driving_fields:
            student["routine_commute"] = st.number_input("Usual days you drive to campus per week",
                min_value=0, max_value=7, value=student.get("routine_commute"), key=f"{st.session_state.workspace}_usual_commute",
                help="Optional. Leave blank to use your recorded routine where available.")
    fields = activity_fields(student)
    if student["sample"]:
        fields = tuple(dict.fromkeys((*fields, "driving_days", "campus_driving_days")))
    with calendar_tab:
        calendar_panel(student, f"plan_calendar_{st.session_state.workspace}", inline=True)
        apply_events = st.checkbox("Use dates from my uploaded calendar", value=settings.get("apply_events", False),
                                   disabled="personal_calendar" not in student, key=f"{key}_{month_key}_events")
    settings.update(use_activity=use_activity, apply_events=apply_events)
    with recorded_tab:
        st.caption("Enter observed activities for periods with complete statements.")
        history_key = f"{key}_history"
        if history_key not in st.session_state:
            student["history_editor_source"] = draft.get("history", student["history"])
        history = st.data_editor(student["history_editor_source"],
            column_order=("period_start", "period_days", "covered", *fields),
            disabled=["period_start", "period_days"], hide_index=True, key=history_key,
            column_config={"covered": st.column_config.CheckboxColumn("Statements complete"),
                           **{name: st.column_config.NumberColumn(activity_label(name), min_value=0, step=1,
                                                                  help=ACTIVITY_HELP.get(name)) for name in fields}})
    sample_schedule = sample_student() if student["sample"] else None
    use_sample_schedule = sample_schedule is not None and start.date() == sample_schedule["month"]
    upcoming = sample_schedule["future"] if use_sample_schedule else calendar_periods(start, end)
    totals, sources = suggested_activities(upcoming, history, fields, saved_schedule=use_sample_schedule,
                                          commute=student.get("routine_commute") if "driving_days" in fields else None,
                                          changes={name: (settings.get(name) or 0) * sign for name, sign in
                                                   (("class_days", 1), ("social_events", 1), ("independent_days", -1))})
    if apply_events and "personal_calendar" in student:
        # Start with the routine distribution, then apply actual dates where the upload covers them.
        upcoming = allocate_month(upcoming, totals)
        mapped = import_activities(upcoming, student["personal_calendar"])
        for name in fields:
            if not mapped[name].equals(upcoming[name]):
                sources[name] = "Uploaded calendar + routine outside its dates"
        upcoming = mapped
        totals = {name: int(upcoming[name].sum()) for name in fields}
    with estimates_tab:
        st.caption("Suggested inputs come from the sample schedule, your recorded routine, or your uploaded calendar.")
        st.dataframe(pd.DataFrame({"Activity": [activity_label(name) for name in fields],
                                   "Source": [sources[name] for name in fields]}), hide_index=True)
    with activities:
        if use_activity:
            st.caption("Use the suggested monthly totals or enter your own. A blank uses the suggestion.")
            columns = st.columns(3 if len(fields) > 4 else 2)
            for index, name in enumerate(fields):
                with columns[index % len(columns)]:
                    units = "days" if name.endswith("_days") else "events"
                    amount = st.number_input(f"{activity_label(name)} ({units} this month)",
                        min_value=0, max_value=(end-start).days if units == "days" else None,
                        value=settings.setdefault("overrides", {}).get(name),
                        placeholder=str(totals[name]), key=f"{key}_{month_key}_{name}_estimate",
                        help=ACTIVITY_HELP.get(name))
                    settings["overrides"][name] = amount
                    st.caption(f"Suggested {totals[name]} · {sources[name]}")
                    if amount is not None:
                        totals[name] = amount
        else:
            st.caption("Your forecast uses spending history and amounts you enter.")
    with bills:
        st.subheader("Bills and planned expenses")
        expenses = expense_fields(student, f"plan_money_{st.session_state.workspace}")
    with st.container():
        draft.update(month=month, history=history)
        problem = plan_issue(student, month, history, expenses, totals, use_activity)
        try:
            prepared = prepare_plan(student, month, history, upcoming, totals if use_activity else {}, apply_events)
        except ValueError as error:
            problem, prepared = problem or str(error), None
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.button("Back", on_click=navigate, args=(1,))
            generate = st.button("Continue to your spending outlook", type="primary", disabled=problem is not None)
            if problem:
                st.caption(problem)
    if not generate or prepared is None or problem is not None:
        return
    start, history_start, history, upcoming = prepared
    student.update(month=start.date(), history_start=history_start, use_activity=use_activity)
    for name, table in (("expenses", expenses), ("history", history), ("future", upcoming)):
        save_table(student, name, table)
    student["plan_revision"] = student.get("plan_revision", 0) + 1
    student.pop("plan_draft", None)
    navigate(3, True)
    st.rerun()


def prepare_plan(student, month, history, upcoming, totals, apply_events):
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
    upcoming = allocate_month(upcoming, totals)
    if apply_events and "personal_calendar" in student:
        history = import_activities(history, student["personal_calendar"])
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
    if use_activity and campus is not None and driving is not None and campus > driving:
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


def reset_forecast_edits(student):
    override_map(student).clear()
    student["forecast_editor_revision"] = student.get("forecast_editor_revision", 0) + 1


def method_label(original, name):
    matches = original.loc[original.expense_category.eq(name), "prediction_method"]
    if matches.empty:
        return "No forecast"
    method = matches.iloc[0]
    if method.startswith("Historical"):
        return "Based on your spending history"
    return method


def forecast_editor(student, original, actual):
    overrides = override_map(student)
    categories = list(dict.fromkeys((*original.expense_category, *BASE_CATEGORIES, *student["custom"])))
    base = original.set_index("expense_category").predicted_january_expenditure_usd
    key = f"outlook_editor_{st.session_state.workspace}_{student['month']}_{student.get('forecast_editor_revision', 0)}"
    if key not in st.session_state:
        student["outlook_editor_defaults"] = dict(overrides)
    defaults = student["outlook_editor_defaults"]
    edited = st.data_editor(pd.DataFrame({
        "Category": categories,
        "Historical monthly average": [actual.get(name) for name in categories],
        "Original forecast": [base.get(name) for name in categories],
        "Estimate source": [method_label(original, name) for name in categories],
        "Your estimate ($)": pd.Series([defaults.get(name) for name in categories], dtype=float),
    }), hide_index=True, key=key, height=430, disabled=["Category", "Historical monthly average", "Original forecast", "Estimate source"],
        column_order=["Category", "Historical monthly average", "Original forecast", "Your estimate ($)", "Estimate source"],
        column_config={"Historical monthly average": USD, "Original forecast": USD,
                       "Your estimate ($)": st.column_config.NumberColumn(format="dollar", min_value=0.,
                           help="Leave blank to use the original forecast. Enter zero for no spending.")})
    overrides.clear()
    overrides.update((name, float(value)) for name, value in zip(edited["Category"], edited["Your estimate ($)"])
                     if pd.notna(value))
    st.button("Restore Original Forecast", on_click=reset_forecast_edits, args=(student,))


def activity_sensitivity(student, original, models, evidence, cap):
    st.subheader("If your activity changes")
    st.caption("Compare 15% less or more planned activity, within the available days. Fixed costs, historical averages "
               "and your overrides stay in place. These scenarios are illustrative.")
    scenarios = activity_scenarios(original, models, evidence, .15)
    amounts = {}
    rows = []
    labels = ("Lower activity (−15%)", "Expected activity", "Higher activity (+15%)")
    for label, table in zip(labels, scenarios.values()):
        forecast = adjustable_forecast(student, table)
        amounts[label] = forecast.set_index("expense_category").predicted_january_expenditure_usd
        limits = goal_rules(student, forecast)
        ranking = [name for name in student["order"] if name in limits and limits[name].locked is None]
        result = optimize_budget(forecast, cap, 0, ranking, limits)
        rows.append({"Activity": label, "Projected spending": amounts[label].sum(),
                     "Target achievable": "Yes" if result.summary["feasible"] else "No",
                     "Reason": result.summary["reason"] or "Within current limits"})
    base = amounts[labels[1]]
    for row in rows:
        row["Change from expected"] = row["Projected spending"] - base.sum()
    st.dataframe(pd.DataFrame(rows), hide_index=True, column_order=(
        "Activity", "Projected spending", "Change from expected", "Target achievable"),
        column_config={"Projected spending": USD, "Change from expected": SIGNED_USD})
    for row in rows:
        if row["Target achievable"] == "No":
            st.caption(row["Activity"] + " · " + row["Reason"].replace("$", r"\$"))
    changes = pd.DataFrame({"Lower activity": amounts[labels[0]] - base,
                            "Higher activity": amounts[labels[2]] - base})
    changes = changes.loc[changes.abs().max(axis=1).gt(.005)]
    if changes.empty:
        st.caption("Projected spending stays the same across these activity scenarios.")
    else:
        st.caption("Categories with a change in projected spending")
        st.dataframe(changes.rename_axis("Category").reset_index(), hide_index=True,
                     column_config={name: SIGNED_USD for name in changes})


def spending_outlook(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Review your spending outlook", "Adjust any category you expect to cost more or less.", month)
    with st.spinner("Preparing your spending forecast…"):
        computed = current_forecast(student)
    if computed is None:
        continue_button("Continue to your spending goal", 4, "Fix the forecast issue before continuing.")
        return
    forecast = computed[0]
    headline, breakdown = st.container(), st.container()
    monthly = observed_months(student)
    actual = monthly.mean()
    st.subheader("Forecast by category")
    st.caption("Edit Your estimate to override a category.")
    forecast_editor(student, forecast, actual)
    edited = adjustable_forecast(student, forecast)
    if edited.empty:
        continue_button("Continue to your spending goal", 4, "Generate a forecast or enter an estimate first.")
        return
    spending = edited.set_index("expense_category").predicted_january_expenditure_usd
    predicted = spending.sum()
    historical=actual.sum() if len(monthly) else None
    delta=predicted-historical if historical is not None else None
    label=f"{'+' if delta >= 0 else '−'}${abs(delta):,.2f}" if delta is not None else "—"
    with headline:
        metric_cards([("Historical monthly average", money(historical) if historical is not None else "—"),
                      ("Projected spending", money(predicted)),("Change from history",label)])
        if historical is None:
            st.caption("A historical comparison needs at least one fully covered statement month.")
    comparison=pd.concat([actual.rename("Historical monthly average"),spending.rename("Projected spending")],axis=1)
    if len(monthly):
        comparison = comparison.fillna(0)
    with breakdown:
        columns = ["Historical monthly average", "Projected spending"] if len(monthly) else ["Projected spending"]
        series = comparison[columns]
        largest = series.max(axis=1).nlargest(6).index
        st.bar_chart(series.loc[largest].fillna(0), horizontal=True, stack=False, height=325)
    continue_button("Continue to your spending goal", 4)

def forecast_statistics(student, computed, forecast, evidence):
    original, models, diagnostics, coefficients, notices = computed
    st.subheader("Forecasting methods")
    st.caption("CampusBudget uses personal spending averages, purchase rates adjusted for activity, and ordinary least squares "
               "regression when it beats the historical-average benchmark on time-ordered development validation. Known expenses "
               "and manual estimates use the amount entered. The bundled student and population benchmarks are simulated.")
    st.caption("Upcoming activity suggestions use recorded routines, explicit plans such as usual campus drives, "
               "and dated calendar entries when selected. These rules estimate inputs for the existing models. "
               "Housing, meals and calendar context do not become new predictors.")
    specs = evidence.get("activity_specs", {})
    table = forecast.set_index("expense_category")
    baseline = original.set_index("expense_category").predicted_january_expenditure_usd
    overrides = override_map(student)
    if models:
        st.subheader("Regression diagnostics")
        st.caption("Centered R² uses a mean-only baseline. Through-origin models report uncentered R². "
                   "Validation MAE and RMSE below are in purchases per period.")
        with st.container(horizontal=True, horizontal_alignment="center", key="regression_selector"):
            category = st.radio("Diagnostic category", list(models), horizontal=True,
                label_visibility="collapsed", key=f"diagnostic_category_{st.session_state.workspace}")
        model = models[category]
        heading(category, "Purchase-frequency regression")
        terms = []
        for name, value in model.params.items():
            factor = (r"\,\mathrm{" + activity_label(name).lower().replace(" ", r"\ ") + "}") if name != "const" else ""
            terms.append(f"{value:+.6f}" + factor)
        st.latex(r"\widehat{\mathrm{purchases}} = " + " ".join(terms).lstrip("+"))
        basis = "Centered" if model.model.k_constant else "Uncentered"
        metric_cards([("Observations", str(int(model.nobs))), (f"{basis} R²", f"{model.rsquared:.3f}"),
                      ("Adjusted R²", f"{model.rsquared_adj:.3f}"), ("F-test p-value", f"{model.f_pvalue:.3g}")])
        with st.spinner(f"Preparing the {category} regression charts…"):
            display_plot(regression_dashboard(category, model, dark=True, compact=True))
        st.subheader("Coefficients")
        st.dataframe(coefficients.loc[coefficients.expense_category.eq(category)].drop(columns="expense_category"),
                     hide_index=True)
        with st.expander("Complete model statistics"):
            st.dataframe(diagnostics.loc[diagnostics.expense_category.eq(category)], hide_index=True)
    else:
        st.caption("This forecast has no fitted regressions. The table explains the method used for each category.")
    holdout = evidence.get("holdout_metrics", pd.DataFrame())
    if not holdout.empty:
        st.subheader("Holdout validation and historical-average benchmark")
        st.dataframe(holdout.rename(columns={"category":"Category", "method":"Method", "mae":"MAE", "rmse":"RMSE"}),
                     hide_index=True)
    st.subheader("Forecast methods by category")
    st.dataframe(pd.DataFrame([
        {"Category": category,
         "Method": row.prediction_method,
         "Predictor": ", ".join(map(activity_label, specs[category].predictors)) if category in specs else "—",
         "Expected purchases": row.predicted_january_purchase_frequency,
         "Average purchase cost": row.historical_average_transaction_cost_usd,
         "Original forecast": baseline.get(category),
         "Projected spending": row.predicted_january_expenditure_usd,
         "Reason": (f"Your estimate replaces the forecast from this method. {row.method_reason}"
                    if overrides.get(category) is not None else row.method_reason)}
        for category, row in table.iterrows()
    ]), hide_index=True, column_config={"Projected spending": USD, "Original forecast": USD,
                 "Average purchase cost": USD, "Expected purchases": ESTIMATE})

    candidates = evidence.get("candidates", pd.DataFrame())
    if not candidates.empty:
        with st.expander("Development model selection"):
            st.dataframe(candidates, hide_index=True)
    st.subheader("Aggregate forecast validation")
    st.caption("Dollar errors from the prior simulated comparison. December was previously examined.")
    performance = pd.read_csv(DATA / "forecast_evaluation.csv")
    st.dataframe(performance.rename(columns={"stage":"Evaluation period", "method":"Method", "mae":"MAE ($)",
                 "rmse":"RMSE ($)", "bias":"Bias ($)", "benchmark_oos_r2":"Benchmark-relative R²"}), hide_index=True)
    if notices:
        with st.expander("Data coverage notes"):
            for notice in notices:
                st.caption(notice)


def swap_priority(student, category, neighbor):
    order = student["order"]
    first, second = order.index(category), order.index(neighbor)
    order[first], order[second] = order[second], order[first]
    student["priority_revision"] = student.get("priority_revision", 0) + 1


def save_rule(student, category, field, key):
    student.setdefault("rule_values", {}).setdefault(category, {})[field] = st.session_state[key]


def protected_expenses(student, forecast):
    options = forecast.expense_category.tolist()
    protected = student.get("protected_categories", [])
    chosen = st.multiselect("Keep these categories at their planned or locked amounts", options,
                            default=[name for name in protected if name in options],
                            key=f"goal_protected_{st.session_state.workspace}_{'|'.join(options)}")
    student["protected_categories"] = [name for name in protected if name not in options] + chosen
    defaults = configured_rule_table(forecast, student).set_index("Category")
    name = category_picker("Category to lock", defaults.index,
                           f"lock_category_{st.session_state.workspace}", current=defaults.index[0])
    values = defaults.loc[name]
    prefix = f"rule_{st.session_state.workspace}_{name}"
    key = f"{prefix}_lock"
    locked = st.checkbox("Lock spending for this category", value=bool(values["Locked"]), key=key,
                         on_change=save_rule, args=(student, name, "Locked", key))
    amount = values["Locked amount"]
    amount_input("Locked spending ($)", student.setdefault("rule_values", {}).setdefault(name, {}),
                 "Locked amount", f"{prefix}_Locked amount",
                 default=float(amount) if pd.notna(amount) else None, optional=True,
                 disabled=not (locked or name in chosen), help="Leave blank to use predicted spending.")


def category_limits(student, forecast):
    defaults = configured_rule_table(forecast, student).set_index("Category")
    st.caption("Choose a category to edit its limits. A minimum protects that amount of spending. "
               "Leave an optional limit blank to remove it.")
    name = category_picker("Category to customize", defaults.index,
                           f"rule_category_{st.session_state.workspace}", current=defaults.index[0])
    values = defaults.loc[name].to_dict()
    prefix = f"rule_{st.session_state.workspace}_{name}"
    locked = bool(values["Locked"]) or name in student.get("protected_categories", [])
    fields = (
        ("Minimum", "Minimum ($)", "The least you want to spend in this category.", True),
        ("Maximum", "Maximum ($)", "The most you want to spend in this category.", True),
        ("Max cut %", "Maximum cut (%)", "For example, 25% keeps at least 75% of predicted spending.", not locked),
    )
    for col, (field, label, help_text, enabled) in zip(st.columns(3), fields):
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


def goal_rules(student,forecast):
    rules=configured_rule_table(forecast,student)
    protected=rules.Category.isin(student.get("protected_categories",[]))
    rules.loc[protected,"Locked"]=True
    return spending_rules(rules,forecast)


def goal_record(student):
    return student.setdefault("monthly_goals",{}).setdefault(str(student["month"]),{})


def financial_amounts(student):
    """Return total money and reserve, with support for the original sample inputs."""
    original_funds = student["funds"] + student["income"]
    plan = student.get("financial_plan", {})
    return plan.get("available", original_funds), plan.get("reserve", original_funds * student["buffer"] / 100)


def budget_cap(student, projected):
    goal = goal_record(student).get("target")
    target = projected if goal is None else goal
    funds, reserve = financial_amounts(student)
    return min(target, funds - reserve) if student.get("finance_enabled", False) else target


def set_demo_goal(student):
    sample = sample_student()
    funds = sample["funds"] + sample["income"]
    reserve = funds * sample["buffer"] / 100
    student["financial_plan"] = {"available": funds, "reserve": reserve}
    workspace = st.session_state.workspace
    st.session_state[f"financial_available_{workspace}"] = funds
    st.session_state[f"financial_reserve_{workspace}"] = reserve
    student["finance_enabled"] = True
    st.session_state[f"goal_finance_{workspace}"] = True
    goal_record(student)["target"] = funds - reserve
    student["goal_revision"] = student.get("goal_revision", 0) + 1


def spending_goal(student):
    heading("How much would you like to spend?", "")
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
    monthly = observed_months(student)
    metric_cards([("Usual monthly spending", money(monthly.sum(axis=1).mean()) if len(monthly) else "—"),
                  ("Projected spending", money(projected))])
    key=f"goal_{st.session_state.workspace}_{student['month']}_{projected:.6f}_{student.get('goal_revision',0)}"
    target_area = st.container()
    _, summary, _ = st.columns([1, 1.5, 1])
    required_reduction = summary.empty()
    with summary.popover("Advanced Preferences"):
        limits_tab, reserve_tab, reduction_tab = st.tabs(["Category limits", "Cash reserve", "Set goal by reduction"])
    with target_area:
        target = spending_goal_inputs(goal_record(student), key, projected, reduction_tab)
    reduction = None if target is None else max(0, projected - target)
    required_reduction.metric("Required reduction", "—" if reduction is None else money(reduction))
    with summary.popover("Manage protected expenses"):
        protected_expenses(student, forecast)
    with limits_tab:
        category_limits(student, forecast)
    with summary:
        with reserve_tab:
            st.caption("Set aside money for savings, emergencies, or future expenses.")
            if student["sample"]:
                st.button("Use the sample reserve", on_click=set_demo_goal, args=(student,))
            finance_key = f"goal_finance_{st.session_state.workspace}"
            st.session_state.setdefault(finance_key, student.get("finance_enabled", False))
            student["finance_enabled"] = st.checkbox("Keep part of my money unspent", key=finance_key)
            available, saved_reserve = financial_amounts(student)
            funds, reserve = available, saved_reserve
            if student["finance_enabled"]:
                financial = student.setdefault("financial_plan", {})
                left, right = st.columns(2)
                with left:
                    funds = amount_input("Total money available ($)", financial, "available",
                        f"financial_available_{st.session_state.workspace}", default=available,
                        help="Include expected income once.")
                with right:
                    reserve = amount_input("Amount to keep unspent ($)", financial, "reserve",
                        f"financial_reserve_{st.session_state.workspace}", default=saved_reserve)
            if student["finance_enabled"]:
                if reserve > funds:
                    st.warning("Amount to keep unspent cannot exceed total money available.")
                else:
                    st.text(f"You have {money(funds)} available. Keeping {money(reserve)} aside leaves "
                            f"{money(funds - reserve)} for spending.")
                    st.caption("The budget uses the lower of that amount and your spending target.")
    limits = goal_rules(student, forecast)
    priority_list(student, limits, forecast)
    ranking = flexible_ranking(student, limits)
    problem = "Enter a monthly spending target. Zero is allowed." if target is None else None
    if student["finance_enabled"] and reserve > funds:
        problem = "Reduce the amount you’re keeping aside, or enter more total money available."
    if problem is None:
        try:
            result = optimize_budget(forecast, budget_cap(student, projected), 0, ranking, limits)
        except ValueError as error:
            problem = str(error)
        else:
            if not result.summary["feasible"]:
                problem = result.summary["reason"] + " Adjust your goal, category limits, or protected expenses."
                problem = problem.replace("$", r"\$")
                if result.summary.get("minimum_feasible_spending_usd") is not None:
                    with st.popover("What limits further cuts?"):
                        st.dataframe(pd.DataFrame(protection_floors(forecast, limits)), hide_index=True,
                                     column_config={"Required spending": USD})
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


def priority_list(student, limits, forecast):
    ranking = flexible_ranking(student, limits)
    section("Which expenses are most important to you?",
            "Drag the expenses you want to protect to the top.")
    _, primary, _ = st.columns([1, 3, 1], gap="large")
    projected = forecast.set_index("expense_category").predicted_january_expenditure_usd
    with primary:
        if ranking:
            labels = {f"{name}  ·  {money(projected[name])}": name for name in ranking}
            key = sha256(repr(sorted(labels)).encode()).hexdigest()[:14]
            st.caption("Protect most")
            sorted_labels = sort_items(list(labels), direction="vertical",
                key=f"priorities_{st.session_state.workspace}_{student.get('priority_revision', 0)}_{key}",
                custom_style="""
                .sortable-component, .sortable-container, .sortable-container-body { background: #0f141b; }
                .sortable-container { counter-reset: priority; }
                .sortable-item, .sortable-item:hover {
                    color: #e8edf2; background: #19212b; padding: .32rem .55rem; margin: .15rem 0;
                    border: 1px solid #2b3642; border-radius: 5px; cursor: grab; font: 14px sans-serif;
                }
                .sortable-item::before { counter-increment: priority; content: "⠿  " counter(priority) ". ";
                                         color: #9caaba; margin-right: .45rem; }
                .sortable-item.dragging { background: #213c3d; }
                """)
            if sorted_labels and len(sorted_labels) == len(labels) and set(sorted_labels) == set(labels):
                names = iter(labels[label] for label in sorted_labels)
                active = set(ranking)
                student["order"] = [next(names) if name in active else name for name in student["order"]]
                ranking = flexible_ranking(student, limits)
            st.caption("Reduce first")
    if ranking:
        with primary, st.popover("Reorder priorities with the keyboard"):
            with st.container():
                name = st.selectbox("Expense to move", ranking, key=f"priority_fallback_{st.session_state.workspace}")
                index = ranking.index(name)
                for column, move, label in zip(st.columns(2), (-1, 1), ("Move up", "Move down")):
                    neighbor = min(len(ranking) - 1, max(0, index + move))
                    column.button(label, disabled=neighbor == index, on_click=swap_priority,
                                  args=(student, name, ranking[neighbor]))


def budget_details(result, month, original=None):
    allocation = result.allocations
    st.download_button("Download My Budget", csv_download(allocation, month), type="primary",
                       icon=":material/download:", file_name=f"campusbudget-{month:%Y-%m}.csv",
                       mime="text/csv", on_click="ignore")
    st.subheader("Spending allocation")
    plot = allocation.set_index("expense_category")[["predicted_january_expenditure_usd", "optimized_spending_usd"]]
    plot = plot.rename(columns={"predicted_january_expenditure_usd":"Forecast","optimized_spending_usd":"Recommended"})
    leading = plot.Forecast.nlargest(8).index
    st.bar_chart(plot.loc[leading], horizontal=True, stack=False, height=390)
    st.subheader("Category breakdown")
    baseline = original.set_index("expense_category").predicted_january_expenditure_usd if original is not None else pd.Series(dtype=float)
    display = allocation.assign(reduction_pct=allocation.reduction_fraction * 100,
                                original_usd=allocation.expense_category.map(baseline)).rename(columns={
        "expense_category": "Category", "predicted_january_expenditure_usd": "Forecast",
        "optimized_spending_usd": "Recommended", "dollar_reduction_usd": "Reduction",
        "reduction_pct": "Reduction (%)", "approximate_affordable_purchases": "Estimated purchases","original_usd":"Original forecast",
    })
    st.dataframe(display, column_order=["Category", "Recommended", "Reduction", "Forecast"],
                 hide_index=True, height=390,
                 column_config={"Original forecast":USD,"Forecast": USD, "Recommended": USD,
                                "Reduction": st.column_config.NumberColumn(format="dollar"),
                                "Reduction (%)": PERCENT, "Estimated purchases": ESTIMATE})

def buffer_sensitivity(scenarios):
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
            st.caption("Shadow prices apply locally at each feasible spending cap.")
            display_plot(shadow_chart(scenarios))

def target_sensitivity(forecast, target, finance_enabled, funds, reserve, ranking, limits):
    st.subheader("If your spending target changes")
    st.caption("Compare a 10% lower and higher target. Your activity plan, category limits and any savings buffer stay the same.")
    rows = []
    allocations = {}
    for label, factor in (("Lower target (−10%)", .9), ("Selected target", 1), ("Higher target (+10%)", 1.1)):
        amount = target * factor
        cap = min(amount, funds - reserve) if finance_enabled else amount
        result = optimize_budget(forecast, cap, 0, ranking, limits)
        summary = result.summary
        rows.append({"Scenario": label, "Target": amount, "Effective cap": cap, "Achievable": summary["feasible"],
                     "Recommended spending": summary.get("optimized_total_usd"),
                     "Reduction": summary.get("total_reduction_usd"), "Reason": summary["reason"]})
        if result.allocations is not None:
            allocations[label] = result.allocations.set_index("expense_category").optimized_spending_usd
    st.dataframe(pd.DataFrame(rows), hide_index=True,
                 column_order=["Scenario", "Target", "Effective cap", "Recommended spending", "Achievable"],
                 column_config={name: USD for name in ("Target", "Effective cap", "Recommended spending")})
    for row in rows:
        if not row["Achievable"]:
            st.caption(row["Scenario"] + " · " + row["Reason"].replace("$", r"\$"))
    if allocations:
        with st.expander("Category allocations by target"):
            details = pd.DataFrame(allocations).rename_axis("Category").reset_index()
            st.dataframe(details, hide_index=True, column_config={name: USD for name in allocations})


def optimization_statistics(result, ranking):
    st.subheader("Optimization model")
    st.caption("Each decision variable is recommended spending for a category. The solver minimizes the sum of "
               "priority weight × (projected spending − recommended spending), subject to category bounds and the spending cap. "
               "Higher weights protect higher priorities. Locked expenses have no priority weight because their amounts are fixed.")
    summary = result.summary
    metric_cards([("Effective spending cap", money(summary["spending_cap_usd"])),
                  ("Minimum feasible budget", money(summary["minimum_feasible_spending_usd"])),
                  ("Weighted reduction", f"{summary['weighted_reduction_objective']:,.2f}")])
    st.caption(f"The spending cap is {'binding' if summary['budget_binding'] else 'not binding'}. "
               f"An additional dollar of cap would locally avoid {summary['budget_shadow_price']:,.2f} units of weighted reduction.")
    priorities = {name: index for index, name in enumerate(ranking, 1)}
    table = result.allocations.assign(Priority=lambda rows: rows.expense_category.map(priorities).astype("Int64"))
    columns = {"expense_category": "Category", "Priority": "Priority", "priority_weight": "Weight",
               "optimized_spending_usd": "Recommended spending",
               "effective_minimum_usd": "Minimum", "effective_maximum_usd": "Maximum",
               "binding_constraints": "Binding restrictions"}
    st.dataframe(table[list(columns)].rename(columns=columns), hide_index=True,
                 column_config={"Recommended spending": USD, "Minimum": USD, "Maximum": USD})


def your_budget(student):
    month = pd.Timestamp(student["month"]).strftime("%B %Y")
    heading("Your personalized budget", "", month)
    evidence = {}
    with st.spinner("Loading your spending forecast…"):
        computed = current_forecast(student, evidence)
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
    funds, reserve = financial_amounts(student)
    limits=goal_rules(student,forecast)
    ranking=flexible_ranking(student,limits)
    with st.container(horizontal=True):
        st.button("Back to spending goal",on_click=navigate,args=(4,))
    try:
        with st.spinner("Calculating your budget…"):
            result=optimize_budget(forecast,cap,0,ranking,limits)
    except ValueError as error:
        st.error(str(error))
        return
    summary=result.summary
    feasible=summary["feasible"]
    if feasible and not st.session_state.get("guided_complete",False):
        st.session_state.guided_complete=True
        st.rerun()
    if not feasible:
        st.warning(("This goal is not achievable. " + summary["reason"]).replace("$", r"\$"))
        return
    overview, scenarios, statistics = st.tabs(["Budget Overview", "Scenario Analysis", "Model Statistics"])
    buffers = None
    if finance_enabled:
        rows = []
        for level in BUFFERS:
            alternative = effective_cap(target, True, funds, level)
            outcome = optimize_budget(forecast, alternative, 0, ranking, limits).summary
            rows.append({**outcome, "buffer_fraction": level, "required_reserve_usd": funds * level})
        buffers = pd.DataFrame(rows)
    with overview:
        metric_cards([("Projected spending", money(projected)),
                      ("Recommended spending", money(summary["optimized_total_usd"])),
                      ("Spending reduction", money(max(0, summary["total_reduction_usd"])))])
        if finance_enabled:
            st.text(f"Available {money(funds)} · Set aside {money(reserve)}")
        budget_details(result, student["month"], original)
        tx = merchant_facts(clean_transactions(student["transactions"], [*BASE_CATEGORIES, *student["custom"]]))
        tx = tx[tx.date.lt(pd.Timestamp(student["month"]))]
        matches = historical_matches(tx, student.get("personal_calendar", pd.DataFrame()), student["month"])
        peers = benchmark()
        profile = student.get("student_type", "All simulated students")
        recommendation_cards(suggest_actions(result.allocations, tx, matches, peers[peers.profile.eq(profile)],
                                    student["profile"], {name for name, rule in limits.items() if rule.locked is not None}), result.allocations)
    with scenarios:
        activity_sensitivity(student, original, computed[1], evidence, cap)
        target_sensitivity(forecast, target, finance_enabled, funds, reserve, ranking, limits)
        buffer_sensitivity(buffers)
    with statistics:
        forecast_statistics(student, computed, forecast, evidence)
        optimization_statistics(result, ranking)
        benchmark_statistics(student, tx, peers, f"research_benchmark_{st.session_state.workspace}")


def main():
    st.set_page_config(page_title="CampusBudget", page_icon=":material/account_balance_wallet:",
                       layout="wide", initial_sidebar_state="collapsed")
    st.html(STYLE + LAYOUT)
    state = st.session_state
    if "student" not in state:
        state.student, state.workspace = blank_student(), 0
    if state.get("page") not in PAGES:
        state.page = PAGES[0]
    student = state.student
    current = PAGES.index(state.page)
    if current:
        _, workflow, _ = st.columns([1, 10, 1])
        with workflow:
            st.html('<p class="cb-workflow-brand">CampusBudget</p>')
            stages = st.columns(5, gap="small")
            completed = state.get("guided_complete", False)
            for index, (column, label) in enumerate(zip(stages, ("History", "Plan", "Outlook", "Goal", "Budget")), 1):
                if completed:
                    column.button(label, key=f"nav_{index}", type="primary" if current == index else "secondary",
                                  width="stretch", disabled=index > current, on_click=navigate, args=(index,))
                else:
                    column.html(f'<span class="cb-step{" cb-step-current" if index == current else ""}">{label}</span>')
            st.progress(current / len(GUIDED_TITLES), text=f"Step {current} of 5")
    # Separate positions let Streamlit clear the old page before the next forecast finishes.
    scroll = st.empty()
    screens = [st.container(key=f"screen_{index}") if index == current else st.empty()
               for index in range(len(PAGES))]
    if state.get("rendered_screen") != current:
        scroll.html(f'<span data-cb-stage="{current}" hidden></span>' + """<script>
        (() => {
          const stage = document.querySelector('[data-cb-stage]')?.dataset.cbStage;
          const root = stage !== undefined && document.querySelector('.st-key-screen_' + stage);
          requestAnimationFrame(() => requestAnimationFrame(() => {
            document.querySelector('[data-testid="stMain"]')?.scrollTo({top: 0, behavior: "instant"});
            document.scrollingElement?.scrollTo({top: 0, behavior: "instant"});
          }));
          if (!root || !window.IntersectionObserver || !Element.prototype.animate) return;
          const reduced = matchMedia('(prefers-reduced-motion: reduce)');
          if (reduced.matches) return;
          const seen = new WeakSet();
          const selector = '.cb-heading, .cb-hero, .cb-section, [data-testid="stMetric"], [data-testid="stVegaLiteChart"]';
          const visibility = new IntersectionObserver(entries => {
            for (const {target, isIntersecting} of entries) {
              if (!isIntersecting) continue;
              visibility.unobserve(target);
              if (!reduced.matches) target.animate(
                [{opacity: .86, translate: '0 5px'}, {opacity: 1, translate: '0 0'}],
                {duration: 280, easing: 'ease-out'}
              );
            }
          });
          const watch = () => root.querySelectorAll(selector).forEach(element => {
            if (seen.has(element)) return;
            seen.add(element);
            visibility.observe(element);
          });
          watch();
          const arrival = new MutationObserver(watch);
          arrival.observe(root, {childList: true, subtree: true});
          setTimeout(() => { arrival.disconnect(); visibility.disconnect(); }, 30000);
        })();
        </script>""", unsafe_allow_javascript=True)
        state.rendered_screen = current
    with screens[current]:
        if current == 0:
            welcome()
        else:
            pages = (spending_history, plan_month, spending_outlook, spending_goal, your_budget)
            if student["sample"]:
                st.html('<p class="cb-sample">Simulated sample student</p>')
            pages[current - 1](student)


if __name__ == "__main__":
    main()
