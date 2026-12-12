"""In-memory transaction preparation and forecasting for the CampusBudget app."""

from io import BytesIO
from pathlib import Path
import re

import numpy as np
import pandas as pd

from optimization import SpendingLimit, optimize_budget
from phase2 import FINAL_MODELS
from prediction import ACTIVITY_COLUMNS, read_inputs, validate_activity
from hybrid import AVERAGE, EXTRA_ACTIVITY, PROFILE_OPTIONS, choose, design, fit_ols, options, predict, scores, statistics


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
            for column in (*ACTIVITY_COLUMNS, *EXTRA_ACTIVITY)
        }, "covered": False})
        start += pd.Timedelta(days=days)
    return pd.DataFrame(rows)


def month_bounds(value):
    start = pd.Timestamp(value).to_period("M").start_time
    return start, start + pd.offsets.MonthBegin()


def sample_student():
    data = read_inputs(SAMPLE_DIR)
    profile = pd.read_csv(SAMPLE_DIR / "student_profile.csv").iloc[0]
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
        "profile": dict(zip(PROFILE_OPTIONS, profile.tolist())),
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
        "profile": {},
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


def validate_schedule(activity, start, end):
    validated = validate_activity(activity, start, end)
    for name in EXTRA_ACTIVITY:
        values = pd.to_numeric(validated[name], errors="coerce")
        if values.isna().any() or not values.mod(1).eq(0).all() or not values.between(0, validated.period_days).all():
            raise ValueError(f"{name.replace('_', ' ').capitalize()} must be whole days within each period.")
    if validated.campus_driving_days.gt(validated.driving_days).any():
        raise ValueError("Days driving to campus cannot exceed all driving days.")
    return validated


def forecast_student(student, evidence=None):
    start, end = month_bounds(student["month"])
    history = validate_schedule(student["history"], student["history_start"], start)
    future = validate_schedule(student["future"], start, end)
    categories = [*BASE_CATEGORIES, *student["custom"]]
    tx = clean_transactions(student["transactions"], categories)
    intervals = pd.IntervalIndex.from_arrays(
        history.period_start, history.period_start + pd.to_timedelta(history.period_days, unit="D"),
        closed="left",
    )
    tx["period"] = intervals.get_indexer(tx.date)
    confirmed = history.index[history.covered.eq(True)]
    included = tx.period.isin(confirmed)
    if (included & tx.category.eq("Review")).any():
        raise ValueError("Resolve transactions marked Review in confirmed statement periods.")
    purchases = tx.loc[included & ~tx.category.isin(NON_PURCHASES)]
    training = history.loc[confirmed].copy()
    counts = purchases.groupby(["period", "category"]).size().unstack(fill_value=0)
    for category in categories:
        training[category] = counts[category].reindex(confirmed, fill_value=0) if category in counts else 0
    days = int(training.period_days.sum())
    notices = [f"Statement coverage: {days} confirmed days across {len(training)} of {len(history)} periods."]
    if history.covered.ne(True).any():
        notices.append("Unconfirmed statement periods were excluded, including transactions dated within them.")
    if days < 90:
        notices.append("Less than 90 confirmed days. Forecasts use historical averages where purchase data are available. "
                       "Aim for three months of complete statements, preferably six or more.")
    elif days < 180:
        notices.append("Six months or more of confirmed statements is recommended for stronger estimates.")
    expenses = student["expenses"].dropna(how="all")
    if not expenses.category.isin(categories).all() or expenses.category.duplicated().any() or not expenses.type.isin(CATEGORY_TYPES).all():
        raise ValueError("Choose a unique category and valid expense type for every expense.")
    manual = expenses.set_index("category").to_dict("index")
    active = set(purchases.category) | set(manual) | set(student["custom"])
    split = max(0, len(training) - (5 if student["sample"] else 4))
    development, holdout = training.iloc[:split], training.iloc[split:]
    can_select = days >= 90 and len(development) >= 12
    forecast_rows, models, fit_rows, coefficient_rows = [], {}, [], []
    candidate_rows, holdout_rows, historical_rows, holdout_errors = [], [], [], []
    activity_specs = {}
    for category in categories:
        if category not in active:
            continue
        setting = manual.get(category, {})
        kind = setting.get("type")
        amounts = purchases.loc[purchases.category.eq(category), "amount_usd"]
        cost = amounts.mean()
        frequency = np.nan
        rationale = ""
        method = ""
        if kind in ("Fixed", "Planned"):
            amount = pd.to_numeric(setting["amount_usd"], errors="coerce")
            if not np.isfinite(amount) or amount < 0:
                raise ValueError(f"Enter a nonnegative USD amount for {category}.")
            method, rationale = f"{kind} expense", "Uses the amount entered in the expense plan."
        elif not days:
            amount, method, rationale = 0.0, "No confirmed history", "Confirm statement coverage or enter a known amount."
        else:
            options_for_category = options(category, student) if kind != "Historical" else [AVERAGE]
            method, rationale = AVERAGE.name, "Length-adjusted purchase rate on confirmed statement days."
            chosen = AVERAGE
            if can_select:
                chosen, candidates = choose(development, category, options_for_category)
                candidate_rows.extend(candidates)
                if chosen != AVERAGE:
                    rationale = "Improved chronological development MAE without a worse RMSE under the selection rules."
                elif len(options_for_category) > 1:
                    rationale = "Activity candidates did not pass the evidence, diagnostics and validation requirements."
                else:
                    rationale = "Routine expense, explicit historical choice, or no relevant activity input."
                for candidate in (AVERAGE, chosen) if chosen != AVERAGE else (AVERAGE,):
                    tested = predict(development, holdout, category, candidate)
                    for index, value in tested.items():
                        holdout_rows.append({"category": category, "method": candidate.name,
                                             "period_start": holdout.at[index, "period_start"],
                                             "observed_purchases": holdout.at[index, category], "predicted_purchases": value})
                    mae, rmse = scores(holdout[category], tested)
                    holdout_errors.append({"category": category, "method": candidate.name, "mae": mae, "rmse": rmse})
            elif len(options_for_category) > 1:
                rationale = "Too little confirmed coverage for development, chronological validation and holdout."
            projected = predict(training, future, category, chosen)
            frequency = projected.sum()
            amount = frequency * cost if len(amounts) else 0.0
            if chosen != AVERAGE:
                activity_specs[category] = chosen
            method = chosen.name.replace("_", " ")
            if chosen.method.startswith("OLS"):
                model = fit_ols(training, category, chosen)
                models[category] = model
                fit_rows.append({"expense_category": category, **statistics(model, chosen)})
                coefficient_rows.extend({"expense_category": category, "term": term, "coefficient": model.params[term],
                                         "standard_error": model.bse[term], "t_test_p": model.pvalues[term]}
                                        for term in model.params.index)
        historical_rows.append({"expense_category": category, "confirmed_days": days,
                                "observed_purchases": len(amounts), "historical_spending_usd": amounts.sum(),
                                "average_cost_usd": cost})
        forecast_rows.append({"expense_category": category, "prediction_method": method, "method_reason": rationale,
                              "historical_average_transaction_cost_usd": cost,
                              "predicted_january_purchase_frequency": frequency,
                              "predicted_january_expenditure_usd": amount,
                              "default_locked": category in BASE_CATEGORIES[-5:] or kind in ("Fixed", "Planned")})
    if not forecast_rows:
        raise ValueError("Add historical purchases and confirm statement coverage, or enter fixed/planned expenses first.")
    if evidence is not None:
        evidence.update(training=training, future=future, activity_specs=activity_specs,
                        candidates=pd.DataFrame(candidate_rows),
                        holdout_predictions=pd.DataFrame(holdout_rows), holdout_metrics=pd.DataFrame(holdout_errors),
                        history_summary=pd.DataFrame(historical_rows))
    return pd.DataFrame(forecast_rows), models, pd.DataFrame(fit_rows), pd.DataFrame(coefficient_rows), notices


def activity_scenarios(forecast, models, evidence, adjustment):
    """Vary forecast exposure while holding model fits and purchase prices fixed."""
    if not 0 <= adjustment <= 1:
        raise ValueError("Activity adjustment must be between 0% and 100%.")
    base = forecast.set_index("expense_category")
    scenarios = {}
    for label, scale in (("Lower activity", 1 - adjustment), ("Base case", 1), ("Higher activity", 1 + adjustment)):
        scenario = base.copy()
        if scale != 1 and evidence.get("activity_specs"):
            future = evidence["future"].copy()
            predictors = {field for spec in evidence["activity_specs"].values() for field in spec.predictors}
            driving_fields = {"driving_days", "campus_driving_days"}
            if predictors & driving_fields:
                predictors.update(driving_fields)
            for field in predictors:
                values = future[field].astype(float) * scale
                future[field] = values.clip(upper=future.period_days) if field.endswith("_days") else values
            for category, spec in evidence["activity_specs"].items():
                if category in models:
                    projected = models[category].predict(design(future, spec)).clip(lower=0)
                else:
                    projected = predict(evidence["training"], future, category, spec)
                frequency = projected.sum()
                scenario.at[category, "predicted_january_purchase_frequency"] = frequency
                scenario.at[category, "predicted_january_expenditure_usd"] = (
                    frequency * base.at[category, "historical_average_transaction_cost_usd"]
                )
        scenarios[label] = scenario.reset_index()
    return scenarios


def scenario_budgets(student, scenarios):
    """Apply the current budget preferences to each scenario independently."""
    funds = (student["override_funds"] if student.get("override") and "override_funds" in student
             else student["funds"] + student["income"])
    results = {}
    for label, scenario in scenarios.items():
        limits = spending_rules(configured_rule_table(scenario, student), scenario)
        order = dict.fromkeys([*student["order"], *limits])
        ranking = [name for name in order if name in limits and limits[name].locked is None]
        results[label] = optimize_budget(scenario, funds, student["buffer"] / 100, ranking, limits)
    return results


def default_rule_table(forecast, sample):
    return pd.DataFrame([
        {"Category": row.expense_category, "Locked": row.default_locked,
         "Locked amount": np.nan, "Minimum": BASE_MINIMUMS.get(row.expense_category, np.nan) if sample else np.nan,
         "Maximum": np.nan, "Max cut %": 25.0 if row.expense_category in ESSENTIALS else 75.0}
        for row in forecast.itertuples(index=False)
    ])


def configured_rule_table(forecast, student):
    rules = default_rule_table(forecast, student["sample"]).set_index("Category")
    for category, fields in student.get("rule_values", {}).items():
        if category in rules.index:
            for field, value in fields.items():
                rules.at[category, field] = value
    return rules.reset_index()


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
