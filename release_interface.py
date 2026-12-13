"""Streamlit controls for optional calendars and actionable budget guidance."""
from contextlib import nullcontext
from pathlib import Path

import pandas as pd
import streamlit as st

from calendar_context import (ACADEMIC_PHASES, DATA, EVENT_TYPES, TRAVEL_MODES, academic_context,
                              academic_from_frame, benchmark, events_from_frame, from_csv,
                              historical_matches, merchant_facts, semester_dates)
from presentation import money


def clear_calendar(student, key):
    student.pop(key,None)
    student[key+"_revision"]=student.get(key+"_revision",0)+1


def calendar_panel(student, key, *, compact=False, inline=False):
    panel = st.popover if compact else st.expander
    with (nullcontext() if inline else panel("Optional calendar CSVs")):
        st.caption("Upload classified local calendar entries or use an example. Review classifications before applying activities. "
                   "Live calendar connections and AI classification are proposed future features.")
        columns=st.columns(2)
        for col,label,name,parser in (
            (columns[0],"Personal calendar","personal_calendar",events_from_frame),
            (columns[1],"Academic calendar","academic_calendar",academic_from_frame),
        ):
            with col:
                source=DATA/(name+".csv")
                st.download_button(f"Download example {label.lower()} CSV",source.read_bytes(),source.name,"text/csv",
                                   key=f"{key}_{name}_download",on_click="ignore")
                upload=st.file_uploader(f"{label} CSV",type="csv",key=f"{key}_{name}_file")
                load=st.button(f"Import {label.lower()}",key=f"{key}_{name}_load",disabled=upload is None)
                example=st.button(f"Use simulated {label.lower()}",key=f"{key}_{name}_example")
                if load or example:
                    try:
                        student[name]=parser(from_csv(upload.getvalue() if load else source.read_bytes()))
                        student[name+"_revision"]=student.get(name+"_revision",0)+1
                        st.success(f"Loaded {len(student[name])} rows.")
                    except ValueError as error:
                        st.error(str(error))
                if name in student:
                    st.button(f"Remove {label.lower()}",key=f"{key}_{name}_clear",
                              on_click=clear_calendar,args=(student,name))
        if "personal_calendar" in student:
            rev=student.get("personal_calendar_revision",0)
            with st.form(f"{key}_review_calendar_{rev}"):
                edits=st.data_editor(student["personal_calendar"],hide_index=True,num_rows="dynamic",
                                     column_config={"category":st.column_config.SelectboxColumn(options=EVENT_TYPES),
                                                    "travel_mode":st.column_config.SelectboxColumn(options=TRAVEL_MODES)})
                if st.form_submit_button("Save calendar classifications"):
                    try:
                        student["personal_calendar"]=events_from_frame(edits)
                        student["personal_calendar_revision"]=rev+1
                        st.rerun()
                    except ValueError as error:
                        st.error(str(error))
        with st.form(f"{key}_academic_dates"):
            left,right=st.columns(2)
            start=left.date_input("Semester start",value=None)
            end=right.date_input("Semester end",value=None)
            if st.form_submit_button("Add semester dates"):
                try:
                    if start is None or end is None:
                        raise ValueError("Enter both semester dates.")
                    phases=semester_dates(start,end)
                    student["academic_calendar"]=pd.concat([student.get("academic_calendar",pd.DataFrame()),phases],
                                                            ignore_index=True).drop_duplicates()
                    st.success("Added early, middle, and late semester intervals.")
                except ValueError as error:
                    st.error(str(error))
        if "academic_calendar" in student:
            rev=student.get("academic_calendar_revision",0)
            with st.form(f"{key}_review_academic_{rev}"):
                edits=st.data_editor(student["academic_calendar"],hide_index=True,num_rows="dynamic",
                                     column_config={"phase":st.column_config.SelectboxColumn(options=ACADEMIC_PHASES)})
                if st.form_submit_button("Save academic periods"):
                    try:
                        student["academic_calendar"]=academic_from_frame(edits)
                        student["academic_calendar_revision"]=rev+1
                        st.rerun()
                    except ValueError as error:
                        st.error(str(error))


def period_context(student):
    start=pd.Timestamp(student["month"])
    end=start+pd.offsets.MonthBegin()
    return academic_context(student.get("academic_calendar",pd.DataFrame()),start,end)


def history_insights(student, transactions, key):
    if transactions.empty:
        return
    with st.expander("Merchant patterns and simulated benchmarks"):
        st.caption("Benchmarks summarize 100 fictional students. They are illustrative comparisons.")
        facts=merchant_facts(transactions)
        scope=st.selectbox("Simulated comparison profile",["All simulated students","Campus-based","Commuter"],
                           index={"Campus-based":1,"Commuter":2}.get(student.get("student_type"),0),key=f"{key}_bench")
        estimates=benchmark()
        estimates=estimates[estimates.profile.eq(scope)]
        selected=facts[facts.category.isin(estimates.category)]
        observed=selected.groupby("category").amount_usd.agg(["size","mean"]).reset_index()
        comparison=observed.merge(estimates,on="category").rename(columns={"category":"Category","size":"Your purchases",
            "mean":"Your average purchase","average_transaction_usd":"Simulated average purchase",
            "mean_monthly_frequency":"Simulated purchases per month","mean_monthly_usd":"Simulated monthly spending"})
        money_cols=["Your average purchase","Simulated average purchase","Simulated monthly spending"]
        st.dataframe(comparison[["Category","Your purchases",*money_cols,"Simulated purchases per month"]],
                     hide_index=True,column_config={col:st.column_config.NumberColumn(format="dollar") for col in money_cols})
        groceries=facts[facts.category.eq("Groceries")]
        if len(groceries):
            st.write(f"Observed grocery delivery merchants account for {groceries.delivery.mean():.0%} of your grocery purchases.")
        recurring=(facts[facts.category.eq("Phone and subscriptions") & ~facts.merchant.isin(["","simulated purchase"])]
                   .groupby("merchant").date.nunique())
        if recurring.ge(2).any():
            st.write("Repeated subscription merchant descriptions", recurring[recurring.ge(2)].index.tolist())
        matches=historical_matches(facts,student.get("personal_calendar",pd.DataFrame()),student["month"])
        if not matches.empty:
            st.caption("These are plausible historical associations. A matching date does not establish causation.")
            grouped=matches.groupby(["event_category","category"]).amount_usd.agg(["size","mean"]).reset_index()
            st.dataframe(grouped.rename(columns={"event_category":"Event type","category":"Expense","size":"Matched purchases",
                                                "mean":"Average matched spending"}),hide_index=True,
                         column_config={"Average matched spending":st.column_config.NumberColumn(format="dollar")})


def recommendation_cards(rows, allocation):
    if not rows:
        return
    st.subheader("Your spending action plan")
    ranked = sorted(rows, key=lambda row: -row["target"])
    st.caption("Savings are estimates. Suggestions leave your budget intact.")
    by_category = allocation.set_index("expense_category")
    details = {}
    summary = []
    for row in ranked:
        if row["target"] < 1:
            continue
        category = row["category"]
        details[category] = row
        if row["units"]:
            action = f"{row['action']} ({row['units']} substitutions)."
        else:
            action = "Review recent purchases for optional costs to trim."
        destination = row["replacement_category"]
        if destination and row["replacement_cost"]:
            headroom = 0.
            if destination in by_category.index:
                budget = by_category.loc[destination]
                headroom = max(0., budget.optimized_spending_usd - budget.predicted_january_expenditure_usd)
            if row["replacement_cost"] > headroom + .005:
                action += f" Make room for {money(row['replacement_cost'])} in {destination.lower()}."
        summary.append({"Category": category, "Suggested action": action,
                        "Estimated net savings": row["net_savings"] if row["units"] else None,
                        "Remaining reduction": row["remaining"]})
    if not summary:
        st.caption("No category needs a reduction of $1 or more.")
        return
    for row in summary:
        action, estimate = st.columns([2.2, 1], gap="large", vertical_alignment="center")
        with action:
            st.subheader(row["Category"])
            st.write(row["Suggested action"])
        with estimate:
            saving = row["Estimated net savings"]
            st.text(f"Estimated savings: {money(saving)}" if saving is not None else "Savings not estimated")
            st.text(f"Remaining reduction: {money(row['Remaining reduction'])}")
        st.divider()
    with st.popover("Recommendation calculations"):
        category = st.selectbox("Category", list(details))
        row = details[category]
        st.text(f"Projected {money(row['predicted'])} · Budgeted {money(row['recommended'])} · Cut {money(row['target'])}")
        if row["historical_count"] and pd.notna(row["average"]):
            st.text(f"{row['historical_count']} observed purchases · {money(row['average'])} average")
        if row["units"]:
            st.text(f"{row['units']} purchases avoided: {money(row['units'] * row['average'])}")
            destination = row["replacement_category"]
            qualifier = f" in {destination.lower()}" if destination else ""
            st.text(f"Additional spending{qualifier}: {money(row['replacement_cost'])}")
            st.caption(f"Assumed cost per alternative: {money(row['alternate_cost'])}")
            st.progress(min(1., row["net_savings"] / row["target"]))
        if pd.notna(row["benchmark"]):
            st.text(f"Simulated peer average: {money(row['benchmark'])} per purchase")
        for note in row["context"]:
            st.caption(note)
