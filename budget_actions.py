"""Forecast edits and rule-based, non-overlapping spending actions."""
from math import ceil, floor

import numpy as np
import pandas as pd


def forecast_overrides(base, overrides, eligible):
    result=base.copy().set_index("expense_category")
    for category, amount in overrides.items():
        if category not in eligible or amount is None:
            continue
        if not np.isfinite(amount) or amount<0:
            raise ValueError("Forecast overrides must be finite and nonnegative.")
        if category not in result.index:
            result.loc[category, ["prediction_method","method_reason","default_locked"]]=[
                "Manual estimate","No qualifying historical forecast",False]
        result.at[category,"predicted_january_expenditure_usd"]=float(amount)
        result.at[category,"predicted_january_purchase_frequency"]=np.nan
    for column in ("predicted_january_expenditure_usd","predicted_january_purchase_frequency",
                   "historical_average_transaction_cost_usd"):
        result[column]=result[column].astype(float)
    return result.reset_index()


# Fractional replacement costs are editable assumptions in code, never quoted prices.
ACTIONS={
    "Dining out":("Replace restaurant meals with home-prepared options",.40,"Groceries"),
    "Coffee and snacks":("Bring coffee or snacks from home",.30,"Groceries"),
    "Groceries":("Swap a planned discretionary basket for lower-cost equivalents",.80,None),
    "Rideshare":("Switch suitable trips to an accessible lower-cost option or split the fare",.60,None),
    "Gas":("Combine discretionary errands to reduce a fuel purchase",.50,None),
    "Parking":("Compare a lower-cost legal parking or transit option",.65,None),
    "Entertainment":("Substitute a free campus event for a paid outing",0,None),
    "Shopping":("Postpone a discretionary purchase",0,None),
    "Personal care":("Substitute a lower-cost equivalent for a discretionary item",.80,None),
    "Laundry":("Compare lower-cost options for the same necessary laundry",.85,None),
    "Miscellaneous":("Postpone a nonessential purchase after reviewing the category",0,None),
    "Phone and subscriptions":("Review an optional recurring subscription for cancellation",0,None),
}


def recommendations(allocation, tx, matches, benchmarks, profile, protected):
    result=[]
    for row in allocation.itertuples():
        category=row.expense_category
        if category in protected or row.dollar_reduction_usd<=.005:
            continue
        history=tx[tx.category.eq(category)]
        historical_n=len(history)
        historical_delivery=int(history.delivery.sum()) if "delivery" in history else 0
        action,ratio,destination=ACTIONS.get(category,("Review optional expenses and compare lower-cost choices",1,None))
        acquisition_cost=row.historical_average_transaction_cost_usd
        context=[]
        supported=True
        if category=="Groceries" and historical_delivery:
            context.append(f"{historical_delivery} of {historical_n} observed grocery purchases used a delivery merchant. Compare pickup or bundle orders. Delivery fees are not separately verified.")
        if category=="Dining out" and "meal plan" in profile.get("Meal plan","").lower() and not profile.get("Meal plan","").startswith("No"):
            context.append("Check which meals your existing meal plan covers before paying for an alternative.")
        if category=="Rideshare":
            nearby=matches[matches.category.eq(category)&matches.walk_minutes.le(20)] if not matches.empty else matches
            if len(nearby): context.append(f"{len(nearby)} historical rideshare purchases had a plausible link to events within a 20-minute estimated walk.")
            context.append("Only switch trips where distance, time, accessibility, safety and weather make the alternative suitable.")
        if category=="Gas" and profile.get("Primary transportation") not in ("Personal vehicle","Combination of methods"):
            supported=False
        if category=="Entertainment" and not matches.empty:
            n=int((matches.category.eq(category)&matches.event_category.eq("Paid recreation")).sum())
            if n:context.append(f"{n} entertainment purchases plausibly matched paid events.")
        if category=="Phone and subscriptions":
            recurring=history.groupby("merchant").date.nunique() if "merchant" in history else pd.Series(dtype=int)
            supported=False
            n=int(recurring.ge(2).sum())
            if n:context.append(f"{n} repeated merchant description(s). Verify the actual charge and whether it is optional before counting cancellation savings.")
        if category in ("Personal care","Laundry"):
            context.append("Keep necessary care and hygiene spending in the plan.")
        assumed=acquisition_cost*ratio
        avoid=acquisition_cost-assumed
        units=0
        if supported and historical_n and np.isfinite(avoid) and avoid>0:
            units=min(floor(row.predicted_january_expenditure_usd/acquisition_cost),ceil(row.dollar_reduction_usd/avoid))
        savings=units*avoid if units else 0.
        replacement=units*assumed if units else 0.
        bench=benchmarks.loc[benchmarks.category.eq(category),"average_transaction_usd"]
        result.append(dict(category=category, predicted=row.predicted_january_expenditure_usd,
                           recommended=row.optimized_spending_usd, target=row.dollar_reduction_usd,
                           historical_count=historical_n, average=acquisition_cost,
                           benchmark=float(bench.iloc[0]) if len(bench) else np.nan,
                           action=action, units=units, alternate_cost=assumed, net_savings=savings,
                           replacement_cost=replacement, replacement_category=destination,
                           remaining=max(0.,row.dollar_reduction_usd-savings), context=context))
    return result
