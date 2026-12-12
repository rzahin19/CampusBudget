"""In-memory transaction preparation and forecasting for the CampusBudget app."""

from io import BytesIO
from pathlib import Path
import re

import numpy as np
import pandas as pd

from optimization import SpendingLimit
from phase2 import FINAL_MODELS
from prediction import ACTIVITY_COLUMNS, diagnose_models, fit_models, read_inputs, validate_activity


NON_PURCHASES = ("Income", "Transfer", "Refund", "Credit card repayment", "Review")
CATEGORY_TYPES = ("Historical", "Fixed", "Planned")
SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"
TRANSACTION_COLUMNS = ["date", "description", "amount_usd", "category"]
EXPENSE_COLUMNS = ["category", "type", "amount_usd"]
ESSENTIALS = ("Groceries", "Utilities", "Gas", "Parking", "Personal care", "Laundry")
BASE_CATEGORIES = [*FINAL_MODELS, "Rent", "Utilities", "Phone and subscriptions",
                   "Academic expenses", "Travel"]
PRIORITIES = ["Groceries", "Utilities", "Gas", "Parking", "Personal care", "Laundry",
              "Rent", "Phone and subscriptions", "Academic expenses", "Travel", "Dining out",
              "Rideshare", "Coffee and snacks", "Entertainment", "Shopping", "Miscellaneous"]
BASE_MINIMUMS = {"Groceries": 200, "Gas": 40, "Dining out": 40, "Personal care": 25, "Laundry": 15}
MERCHANTS = {
    "Groceries": r"grocery|groceries|supermarket|aldi|kroger|trader joe|whole foods",
    "Dining out": r"restaurant|pizza|chipotle|mcdonald|dining|grill|takeout",
    "Coffee and snacks": r"coffee|cafe|café|starbucks|dunkin|snack|vending",
    "Gas": r"^gas$|gas station|fuel|shell|chevron|exxon|speedway",
    "Rideshare": r"\buber\b|\blyft\b|rideshare",
    "Parking": r"parking|parkmobile|meter",
    "Entertainment": r"cinema|concert|movie|bowling|theater|theatre|ticketmaster",
    "Shopping": r"amazon|target|walmart|shopping|apparel",
    "Personal care": r"pharmacy|haircut|barber|salon|cvs|walgreens",
    "Laundry": r"laundry|laundromat|wash and fold",
    "Rent": r"\brent\b|housing",
    "Utilities": r"utilities|electric|water bill|natural gas",
    "Phone and subscriptions": r"phone|wireless|netflix|spotify|subscription",
    "Academic expenses": r"textbook|bookstore|tuition|course fee",
    "Travel": r"airline|amtrak|hotel|flight|airfare",
}
NON_PURCHASE_RULES = {
    "Credit card repayment": r"credit card payment|card repayment|card payment|payment thank",
    "Transfer": r"transfer|\bzelle\b|\bvenmo\b|\bcash app\b",
    "Refund": r"refund|reversal|returned purchase",
    "Income": r"payroll|direct deposit|salary|stipend|interest paid",
}


def read_transaction_csv(contents):
    try:
        raw = pd.read_csv(BytesIO(contents), dtype="string")
    except (ValueError, UnicodeError):
        raise ValueError("The file could not be read as a UTF-8, comma-separated CSV.") from None
    if raw.empty or len(raw.columns) < 3:
        raise ValueError("Provide a CSV with a header, at least three columns, and transaction rows.")
    return raw


def classify(description, is_purchase):
    description = description.casefold()
    for category, pattern in NON_PURCHASE_RULES.items():
        if re.search(pattern, description):
            return category
    if not is_purchase:
        return "Review"
    return next((name for name, pattern in MERCHANTS.items() if re.search(pattern, description)),
                "Review")


def money_column(series):
    normalized = series.astype("string").str.strip()
    normalized = normalized.str.replace(r"^\((.*)\)$", r"-\1", regex=True)
    return pd.to_numeric(normalized.str.replace(r"[$,\s]", "", regex=True), errors="coerce")


def normalize_import(raw, date, description, amount, convention, credit=None, day_first=False):
    columns = [date, description, amount] + ([credit] if convention == "Separate debit and credit" else [])
    if len(set(columns)) != len(columns) or any(column not in raw for column in columns):
        raise ValueError("Map each required field to a different CSV column.")
    try:
        dates = pd.to_datetime(raw[date], errors="coerce", format="mixed", dayfirst=day_first)
    except ValueError:
        raise ValueError("Use date-only values or a consistent time zone in the date column.") from None
    if not pd.api.types.is_datetime64_any_dtype(dates):
        raise ValueError("Use date-only values or a consistent time zone in the date column.")
    amounts = money_column(raw[amount])
    if convention == "Separate debit and credit":
        credits = money_column(raw[credit])
        debit_missing = raw[amount].fillna("").str.strip().eq("")
        credit_missing = raw[credit].fillna("").str.strip().eq("")
        amounts = amounts.mask(debit_missing, 0).abs()
        credits = credits.mask(credit_missing, 0).abs()
        amounts = (amounts - credits).mask(amounts.gt(0) & credits.gt(0))
        is_purchase = amounts.gt(0)
    else:
        is_purchase = amounts.lt(0) if convention == "Purchases are negative" else amounts.gt(0)
    bad = dates.isna() | ~np.isfinite(amounts.astype(float)) | amounts.eq(0)
    if bad.any():
        raise ValueError(f"{int(bad.sum())} row(s) have an invalid date, zero/invalid amount, "
                         "or both debit and credit entries. Correct the CSV and import again.")
    descriptions = raw[description].fillna("").astype(str)
    categories = [classify(value, purchase) for value, purchase in zip(descriptions, is_purchase)]
    return pd.DataFrame({"date": dates.dt.date, "description": descriptions,
                         "amount_usd": amounts.abs().astype(float), "category": categories})


def calendar_periods(start, end, typical=None):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if start >= end:
        raise ValueError("Calendar start must be before the end of the selected range.")
    typical = typical or {}
    rows = []
    while start < end:
        days = min(7, (end - start).days)
        rows.append({"period_start": start.date(), "period_days": days, **{
            column: min(days, typical.get(column, 0)) if column.endswith("_days")
            else round(typical.get(column, 0) * days / 7)
            for column in ACTIVITY_COLUMNS
        }})
        start += pd.Timedelta(days=days)
    return pd.DataFrame(rows)


def month_bounds(value):
    start = pd.Timestamp(value).to_period("M").start_time
    return start, start + pd.offsets.MonthBegin()


def sample_student():
    data = read_inputs(SAMPLE_DIR)
    finances = data["january_finances"].iloc[0]
    transactions = data["historical_transactions"].assign(
        description="Simulated purchase", date=lambda rows: pd.to_datetime(rows.date).dt.date
    )[TRANSACTION_COLUMNS]
    expenses = []
    for row in data["category_settings"].itertuples():
        if row.type != "variable":
            expenses.append({"category": row.category,
                             "type": {"fixed": "Fixed", "monthly_average": "Historical",
                                      "planned": "Planned"}[row.type],
                             "amount_usd": row.fixed_january_usd})
    return {
        "sample": True, "transactions": transactions, "custom": {},
        "expenses": pd.DataFrame(expenses, columns=EXPENSE_COLUMNS),
        "history": data["historical_activity"].assign(period_start=lambda rows:
                                                     pd.to_datetime(rows.period_start).dt.date),
        "future": data["january_activity"].assign(period_start=lambda rows:
                                                 pd.to_datetime(rows.period_start).dt.date),
        "history_start": pd.Timestamp(data["historical_activity"].period_start.iloc[0]).date(),
        "month": month_bounds(data["january_activity"].period_start.iloc[0])[0].date(),
        "funds": float(finances.starting_available_funds_usd),
        "income": float(finances.january_income_usd),
        "buffer": int(finances.buffer_percent),
        "order": PRIORITIES.copy(),
    }


def blank_student():
    month = pd.Timestamp.today().to_period("M").start_time + pd.offsets.MonthBegin()
    history_start = month - pd.offsets.MonthBegin(3)
    return {
        "sample": False, "transactions": pd.DataFrame(columns=TRANSACTION_COLUMNS),
        "expenses": pd.DataFrame(columns=EXPENSE_COLUMNS), "custom": {},
        "history": calendar_periods(history_start, month),
        "future": calendar_periods(*month_bounds(month)),
        "history_start": history_start.date(), "month": month.date(),
        "funds": 0.0, "income": 0.0, "buffer": 15, "order": PRIORITIES.copy(),
    }


def clean_transactions(table, allowed_categories):
    table = table.dropna(how="all").copy()
    if table.empty:
        return table.assign(date=pd.Series(dtype="datetime64[ns]"), amount_usd=pd.Series(dtype=float))
    table["date"] = pd.to_datetime(table["date"], errors="coerce")
    table["amount_usd"] = pd.to_numeric(table["amount_usd"], errors="coerce")
    if (table["date"].isna().any() or table["amount_usd"].isna().any()
            or not np.isfinite(table["amount_usd"]).all()
            or table["amount_usd"].le(0).any()):
        raise ValueError("Every transaction needs a valid date and a positive USD amount.")
    if not table["category"].isin([*allowed_categories, *NON_PURCHASES]).all():
        raise ValueError("Choose an expense or excluded classification for every transaction.")
    return table


def history_summary(transactions):
    purchases = transactions.loc[~transactions["category"].isin(NON_PURCHASES)].copy()
    purchases["month"] = purchases["date"].dt.to_period("M").astype(str)
    purchases["week_start"] = purchases["date"].dt.to_period("W-SUN").dt.start_time
    monthly = purchases.pivot_table(index="month", columns="category", values="amount_usd",
                                    aggfunc="sum", fill_value=0)
    weekly = purchases.groupby(["week_start", "category"]).size().unstack(fill_value=0)
    if len(weekly):
        weeks = pd.date_range(weekly.index.min(), weekly.index.max(), freq="W-MON")
        weekly = weekly.reindex(weeks, fill_value=0).rename_axis("week_start")
    if len(monthly):
        months = pd.period_range(monthly.index[0], monthly.index[-1], freq="M").astype(str)
        monthly = monthly.reindex(months, fill_value=0).rename_axis("month")
    totals = purchases.groupby("category")["amount_usd"].agg(
        purchases="size", average_purchase_usd="mean", historical_spending_usd="sum"
    )
    return totals, monthly, weekly


def forecast_student(student):
    """Fit through-origin regressions on the selected calendar, with explicit fallbacks."""
    start, end = month_bounds(student["month"])
    history_start = pd.Timestamp(student["history_start"])
    historical = validate_activity(student["history"], history_start, start)
    future = validate_activity(student["future"], start, end)
    categories = [*BASE_CATEGORIES, *student["custom"]]
    transactions = clean_transactions(student["transactions"], categories)
    in_window = transactions["date"].ge(history_start) & transactions["date"].lt(start)
    if (in_window & transactions["category"].eq("Review")).any():
        raise ValueError("Resolve the transactions marked Review in the historical period.")
    purchases = transactions.loc[in_window & ~transactions["category"].isin(NON_PURCHASES)].copy()
    notices = []
    ignored = (~in_window & ~transactions["category"].isin(NON_PURCHASES)).sum()
    if ignored:
        notices.append(f"{ignored} purchase(s) outside the historical calendar were excluded.")
    expenses = student["expenses"].dropna(how="all").copy()
    if (not expenses["category"].isin(categories).all() or expenses["category"].duplicated().any()
            or not expenses["type"].isin(CATEGORY_TYPES).all()):
        raise ValueError("Choose a unique category and an expense type for each profile row.")
    manual = expenses.set_index("category").to_dict("index")
    intervals = pd.IntervalIndex.from_arrays(
        historical["period_start"], historical["period_start"]
        + pd.to_timedelta(historical["period_days"], unit="D"), closed="left"
    )
    purchases["period"] = intervals.get_indexer(purchases["date"])
    counts = purchases.groupby(["period", "category"]).size().unstack(fill_value=0)
    counts = counts.reindex(historical.index, fill_value=0)
    averages = purchases.groupby("category")["amount_usd"].mean()
    active = set(purchases.category) | set(manual) | set(student["custom"])
    # The seven-day rows include quiet weeks and the exact number of days in boundary periods.
    training = historical.copy()
    specifications, fallback, rows = {}, {}, []
    for category in categories:
        if category not in active:
            continue
        setting = manual.get(category)
        if setting is not None or category not in FINAL_MODELS and category not in student["custom"]:
            continue
        predictors = FINAL_MODELS.get(category, [student["custom"].get(category)])
        predictor = predictors[0]
        training[category] = counts[category] if category in counts else 0
        y = training[category]
        if predictor is None:
            fallback[category] = "Historical frequency average"
        elif len(training) < 6 or training[predictor].gt(0).sum() < 3 or y.gt(0).sum() < 3:
            fallback[category] = "Historical frequency fallback"
            notices.append(f"{category}: too few periods with activity or purchases for stable OLS.")
        else:
            specifications[category] = [predictor]
    models = fit_models(training, specifications)
    diagnostics, coefficients = pd.DataFrame(), pd.DataFrame()
    if models:
        diagnostics, coefficients, _ = diagnose_models(training, models)
    missing = [name for name in FINAL_MODELS if name not in active]
    if missing:
        notices.append("No historical purchases or expense entry for: " + ", ".join(missing) + ".")

    for category in categories:
        if category not in active:
            continue
        setting = manual.get(category, {})
        kind = setting.get("type")
        cost = averages.get(category, np.nan)
        frequency = np.nan
        purchase_rows = purchases.loc[purchases["category"].eq(category)]
        if kind in ("Fixed", "Planned"):
            amount = pd.to_numeric(setting.get("amount_usd"), errors="coerce")
            if not np.isfinite(amount) or amount < 0:
                raise ValueError(f"Enter a nonnegative USD amount for {category}.")
            method = f"{kind} expense"
        elif category in models:
            model = models[category]
            raw = model.predict(future[model.model.exog_names])
            frequency = raw.clip(lower=0).sum()
            amount = frequency * cost
            method = "Activity regression"
            if raw.lt(0).any():
                notices.append(f"{category}: negative period predictions were set to zero.")
        elif category in fallback:
            frequency = len(purchase_rows) / historical.period_days.sum() * future.period_days.sum()
            amount = frequency * cost if pd.notna(cost) else 0.0
            method = fallback[category]
            if len(purchase_rows) == 0:
                notices.append(f"{category}: no historical purchases. Its estimate is $0.")
        else:
            months = pd.period_range(history_start, start - pd.Timedelta(days=1), freq="M")
            monthly = purchase_rows.groupby(purchase_rows["date"].dt.to_period("M"))["amount_usd"].sum()
            amount = monthly.reindex(months, fill_value=0).mean()
            method = "Historical monthly spending"
            if purchase_rows.empty:
                notices.append(f"{category}: no historical purchases. Its estimate is $0.")
            elif history_start.day != 1:
                notices.append(f"{category}: its monthly average includes a partial first month.")
        rows.append({"expense_category": category, "prediction_method": method,
                     "historical_average_transaction_cost_usd": cost,
                     "predicted_january_purchase_frequency": frequency,
                     "predicted_january_expenditure_usd": amount,
                     "default_locked": category in BASE_CATEGORIES[-5:] or kind in ("Fixed", "Planned")})
    if not rows:
        raise ValueError("Add historical purchases or enter fixed/planned expenses first.")
    return pd.DataFrame(rows), models, diagnostics, coefficients, notices


def default_rule_table(forecast, sample):
    return pd.DataFrame([
        {"Category": row.expense_category, "Locked": row.default_locked,
         "Locked amount": np.nan, "Minimum": BASE_MINIMUMS.get(row.expense_category, np.nan) if sample else np.nan,
         "Maximum": np.nan, "Max cut %": 25.0 if row.expense_category in ESSENTIALS else 75.0}
        for row in forecast.itertuples(index=False)
    ])


def spending_rules(table, forecast):
    predicted = forecast.set_index("expense_category")["predicted_january_expenditure_usd"]
    def optional(value):
        return float(value) if pd.notna(value) else None
    limits = {}
    for category, locked, lock, lower, upper, reduction in table.itertuples(index=False, name=None):
        fixed = (optional(lock) if pd.notna(lock) else predicted[category]) if locked else None
        cut = optional(reduction)
        limits[category] = SpendingLimit(optional(lower), optional(upper),
                                         cut / 100 if cut is not None and not locked else None,
                                         fixed)
    return limits
