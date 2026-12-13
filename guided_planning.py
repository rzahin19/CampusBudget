"""Presentation and goal calculations for the guided CampusBudget workflow."""

import pandas as pd
import streamlit as st

from student_forecasting import NON_PURCHASES


def complete_month_history(transactions, coverage, before):
    """Return comparable monthly totals and included purchases for affirmed full months."""
    confirmed = set()
    for row in coverage.loc[coverage.covered.eq(True)].itertuples():
        for day in pd.date_range(row.period_start, periods=int(row.period_days)):
            if day < pd.Timestamp(before):
                confirmed.add(day)
    months = sorted({day.to_period("M") for day in confirmed})
    full = [month for month in months if all(
        date in confirmed for date in pd.date_range(month.start_time, month.end_time.normalize()))]
    purchases = transactions.loc[
        transactions.date.dt.to_period("M").isin(full) & ~transactions.category.isin(NON_PURCHASES)
    ].copy()
    purchases["month"] = purchases.date.dt.to_period("M")
    totals = purchases.pivot_table(index="month", columns="category", values="amount_usd", aggfunc="sum",fill_value=0.)
    totals = totals.reindex(index=pd.PeriodIndex(full, freq="M"),fill_value=0.)
    return totals, purchases


def adjust_goal(projected, field, value):
    """Apply exactly one input to the shared spending cap and display all equivalents."""
    if field=="cut_percent":
        target=projected * (1-min(max(0,float(value)),100)/100)
    elif field=="cut_dollars":
        target=max(0,projected-float(value))
    else:
        target=max(0,float(value))
    reduction=max(0,projected-target)
    return {"target":target,"cut_dollars":reduction,"cut_percent":100*reduction/projected if projected else 0.}


def effective_cap(target, finance_enabled, funds, buffer):
    return min(target, funds*(1-buffer)) if finance_enabled else target


def goal_edits(values, prefix, projected, field):
    key=f"{prefix}_{field}"
    value=st.session_state.get(key)
    if value is None:
        updated = dict.fromkeys(("target", "cut_dollars", "cut_percent"))
    else:
        updated = adjust_goal(projected, field, value)
    values.update(updated)
    for name,new_amount in updated.items():
        st.session_state[f"{prefix}_{name}"]=new_amount


def spending_goal_inputs(values, prefix, projected):
    default=values.get("target",projected)
    canonical = (adjust_goal(projected, "target", default) if default is not None
                 else dict.fromkeys(("target", "cut_dollars", "cut_percent")))
    values.update(canonical)
    _, target, _ = st.columns([1, 1.5, 1])
    options = st.popover("Edit the reduction instead")
    columns = [target, *options.columns(2)]
    for column,(field,label,step,maximum,format_) in zip(columns,(
        ("target","Target monthly spending ($)",50.,90_071_992_547_409.,"%.2f"),
        ("cut_dollars","Desired reduction ($)",50.,90_071_992_547_409.,"%.2f"),
        ("cut_percent","Desired reduction (%)",1.,100.,"%.2f"),
    )):
        key=f"{prefix}_{field}"
        if key not in st.session_state:
            st.session_state[key]=canonical[field]
        column.number_input(label,min_value=0.,max_value=maximum,value=None,step=step,format=format_,
                            key=key,on_change=goal_edits,args=(values,prefix,projected,field),
                            disabled=projected==0 and field!="target")
    return values["target"]


def protection_floors(forecast, limits):
    """Explain existing solver bounds without adjusting them."""
    rows=[]
    for row in forecast.itertuples():
        category=row.expense_category
        rule=limits[category]
        if rule.locked is not None:
            amount,reason=rule.locked,"Protected or locked"
        else:
            cut=row.predicted_january_expenditure_usd*(1-rule.max_reduction) if rule.max_reduction is not None else 0.
            minimum=rule.minimum or 0.
            amount=max(cut,minimum)
            reason="Minimum spending" if minimum>=cut else "Maximum permitted reduction"
        if amount>0:
            rows.append({"Category":category,"Restriction":reason,"Required spending":amount})
    return sorted(rows,key=lambda row:-row["Required spending"])


def step_weeks(calendar, old, start, end):
    """Keep exact unchanged activity periods and affirmed day coverage when dates move."""
    from student_forecasting import calendar_periods
    retained=old.copy()
    retained["period_start"]=pd.to_datetime(retained.period_start).dt.date
    saved=retained.set_index(["period_start","period_days"])
    covered=set()
    for row in retained.loc[retained.covered.eq(True)].itertuples():
        covered.update(pd.date_range(row.period_start,periods=int(row.period_days)))
    draft=calendar_periods(start,end,calendar)
    for index,row in draft.iterrows():
        key=(row.period_start,row.period_days)
        if key in saved.index:
            for field,value in saved.loc[key].items():
                draft.at[index,field]=value
        draft.at[index,"covered"]=all(day in covered for day in pd.date_range(row.period_start,periods=int(row.period_days)))
    return draft
