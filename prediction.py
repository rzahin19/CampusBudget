"""CampusBudget Phase 1. Read simulated data and forecast January spending."""

import argparse
import warnings
from pathlib import Path
from zipfile import ZipFile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm


MODELS = {
    "Groceries": ["campus_days"],
    "Dining out": ["campus_days", "social_events"],
    "Coffee and snacks": ["class_days", "exam_days"],
    "Gas": ["commuting_days"],
    "Rideshare": ["social_events", "commuting_days"],
    "Parking": ["commuting_days"],
    "Entertainment": ["social_events"],
    "Shopping": ["campus_days"],
    "Personal care": ["campus_days"],
    "Laundry": ["campus_days"],
    "Miscellaneous": ["campus_days"],
}
OTHER_METHODS = {
    "Rent": "fixed",
    "Utilities": "monthly_average",
    "Phone and subscriptions": "fixed",
    "Academic expenses": "planned",
    "Travel": "planned",
}
ACTIVITY_COLUMNS = sorted({column for columns in MODELS.values() for column in columns})
FILES = ("historical_transactions", "historical_activity", "january_activity",
         "category_settings", "january_finances")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_inputs(source):
    """Accept the supplied ZIP or a directory containing its CSV files."""
    source = Path(source)
    if source.is_dir():
        return {name: pd.read_csv(source / f"{name}.csv") for name in FILES}
    with ZipFile(source) as archive:
        return {
            name: pd.read_csv(archive.open(f"campusbudget/{name}.csv"))
            for name in FILES
        }


def validate_activity(activity, start, end):
    activity = activity.copy()
    activity["period_start"] = pd.to_datetime(activity["period_start"], format="%Y-%m-%d")
    activity = activity.sort_values("period_start").reset_index(drop=True)
    numeric = activity[["period_days", *ACTIVITY_COLUMNS]].apply(pd.to_numeric)
    require(np.isfinite(numeric).all().all() and numeric.ge(0).all().all()
            and numeric.mod(1).eq(0).all().all(), "Activity counts must be nonnegative integers.")
    activity[numeric.columns] = numeric.astype(int)
    days = activity["period_days"]
    require(len(activity) > 0 and days.between(1, 7).all(), "Invalid activity period lengths.")
    day_columns = [col for col in ACTIVITY_COLUMNS if col.endswith("_days")]
    require(activity[day_columns].le(days, axis=0).all().all(),
            "Activity day counts exceed a period length.")
    starts = activity["period_start"]
    stops = starts + pd.to_timedelta(days, unit="D")
    require(starts.iloc[0] == pd.Timestamp(start) and stops.iloc[-1] == pd.Timestamp(end)
            and np.array_equal(stops.iloc[:-1].to_numpy(), starts.iloc[1:].to_numpy()),
            f"Activity periods must cover {start} through {end} (exclusive) with no gaps or overlap.")
    return activity


def prepare_history(transactions, activity):
    transactions = transactions.copy()
    dates = pd.to_datetime(transactions["date"], format="%Y-%m-%d")
    amounts = pd.to_numeric(transactions["amount_usd"])
    require(np.isfinite(amounts).all() and amounts.gt(0).all(),
            "Historical amounts must be finite and positive.")
    require(transactions["category"].isin([*MODELS, *OTHER_METHODS]).all(),
            "Historical data contains an unknown expense category.")
    periods = pd.IntervalIndex.from_arrays(
        activity["period_start"],
        activity["period_start"] + pd.to_timedelta(activity["period_days"], unit="D"),
        closed="left",
    )
    positions = periods.get_indexer(dates)
    require((positions >= 0).all(), "A transaction date falls outside the historical periods.")
    transactions["date"] = dates
    transactions["amount_usd"] = amounts
    transactions["period_start"] = activity["period_start"].iloc[positions].to_numpy()
    counts = transactions.groupby(["period_start", "category"]).size().unstack(fill_value=0)
    counts = counts.reindex(index=activity["period_start"], columns=list(MODELS), fill_value=0)
    regression_data = activity.join(counts, on="period_start")
    averages = transactions.groupby("category")["amount_usd"].agg(
        historical_average_transaction_cost_usd="mean", historical_transaction_count="size"
    ).reindex([*MODELS, *OTHER_METHODS])
    averages.index.name = "expense_category"
    averages["historical_transaction_count"] = averages["historical_transaction_count"].fillna(0).astype(int)
    require(averages.loc[list(MODELS), "historical_transaction_count"].gt(0).all(),
            "A modeled category lacks a historical transaction cost.")
    return transactions, regression_data, averages


def fit_models(data, specifications=MODELS):
    return {category: sm.OLS(data[category], data[predictors], hasconst=False).fit()
            for category, predictors in specifications.items()}


def diagnose_models(data, models):
    diagnostics, coefficients, summaries = [], [], []
    for category, model in models.items():
        predictors = model.model.exog_names
        x, y = data[predictors], data[category]
        loo_errors = []
        loo_rank_deficient = False
        for index in data.index:
            train_x = x.drop(index)
            loo_rank_deficient |= np.linalg.matrix_rank(train_x) < len(predictors)
            fold = sm.OLS(y.drop(index), train_x, hasconst=False).fit()
            loo_errors.append(y.loc[index] - fold.predict(x.loc[[index]]).iloc[0])
        vif = {}
        for predictor in predictors if len(predictors) > 1 else []:
            other = x.drop(columns=predictor)
            auxiliary = sm.OLS(x[predictor], sm.add_constant(other, has_constant="add")).fit()
            unexplained = 1 - auxiliary.rsquared
            vif[predictor] = (np.nan if pd.isna(unexplained) else
                              1 / unexplained if unexplained > 0 else np.inf)
        large = np.abs(model.get_influence().resid_studentized_internal) > 2
        flags = []
        if (model.params < 0).any():
            flags.append("negative coefficient")
        if (model.pvalues >= 0.05).any():
            flags.append("p-value >= 0.05")
        if model.pvalues.isna().any():
            flags.append("undefined p-value")
        if any(value >= 5 for value in vif.values()):
            flags.append("VIF >= 5")
        if any(pd.isna(value) for value in vif.values()):
            flags.append("undefined VIF")
        if large.any():
            flags.append("large studentized residual")
        if model.model.rank < len(predictors) or loo_rank_deficient:
            flags.append("rank deficient fit or validation fold")
        diagnostics.append({
            "expense_category": category, "observations": int(model.nobs),
            "r_squared_uncentered": model.rsquared,
            "adjusted_r_squared_uncentered": model.rsquared_adj,
            "mae": np.abs(model.resid).mean(), "rmse": np.sqrt(np.mean(model.resid ** 2)),
            "loocv_mae": np.mean(np.abs(loo_errors)),
            "large_error_periods": ", ".join(data.loc[large, "period_start"].dt.strftime("%Y-%m-%d")),
            "review_flags": "; ".join(flags),
        })
        for predictor in predictors:
            coefficients.append({
                "expense_category": category, "predictor": predictor,
                "coefficient": model.params[predictor], "standard_error": model.bse[predictor],
                "p_value": model.pvalues[predictor], "vif": vif.get(predictor),
            })
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="kurtosistest.*")
            summary = model.summary(yname=category, title=f"{category} | OLS through the origin")
        summaries.append(summary.as_text())
    return pd.DataFrame(diagnostics), pd.DataFrame(coefficients), "\n\n".join(summaries) + "\n"


def forecast_january(models, january, transactions, averages, settings):
    """Return category totals and auditable period-level raw and floored frequencies."""
    settings = settings.set_index("category")
    require(settings.index.is_unique, "Category settings must have one row per category.")
    expected_types = {**dict.fromkeys(MODELS, "variable"), **OTHER_METHODS}
    require(settings["type"].to_dict() == expected_types, "Unexpected category settings or methods.")
    historical_months = pd.period_range("2026-09", "2026-12", freq="M")
    utilities = transactions.loc[transactions["category"].eq("Utilities")]
    monthly_utilities = utilities.groupby(utilities["date"].dt.to_period("M"))["amount_usd"].sum()
    monthly_utilities = monthly_utilities.reindex(historical_months, fill_value=0)
    rows, periods = [], []
    for category, method in expected_types.items():
        cost = averages.at[category, "historical_average_transaction_cost_usd"]
        frequency, negative_periods = np.nan, 0
        if category in models:
            raw = models[category].predict(january[models[category].model.exog_names])
            floored = raw.clip(lower=0)
            negative_periods = int(raw.lt(0).sum())
            frequency = floored.sum()
            expenditure = frequency * cost
            periods.append(january[["period_start", "period_days"]].assign(
                expense_category=category, raw_predicted_frequency=raw,
                predicted_frequency=floored, negative_prediction_floored=raw.lt(0),
            ))
            method = "OLS through origin × historical average transaction cost"
        elif method == "monthly_average":
            expenditure = monthly_utilities.mean()
            method = "Historical mean monthly spending"
        else:
            expenditure = pd.to_numeric(settings.at[category, "fixed_january_usd"])
            require(np.isfinite(expenditure) and expenditure >= 0, f"Invalid January amount for {category}.")
            method = {"fixed": "Known monthly amount", "planned": "Planned January amount"}[method]
        rows.append({
            "expense_category": category, "prediction_method": method,
            "historical_average_transaction_cost_usd": cost,
            "predicted_january_purchase_frequency": frequency,
            "predicted_january_expenditure_usd": expenditure,
            "negative_prediction_periods": negative_periods,
        })
    forecast = pd.DataFrame(rows)
    forecast.loc[len(forecast), [
        "expense_category", "predicted_january_expenditure_usd", "negative_prediction_periods"
    ]] = ["Total", forecast["predicted_january_expenditure_usd"].sum(),
          forecast["negative_prediction_periods"].sum()]
    return forecast, pd.concat(periods, ignore_index=True)


def save_plots(data, models, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for category, model in models.items():
        actual, fitted = data[category], model.fittedvalues
        fig, (residual_ax, prediction_ax) = plt.subplots(1, 2, figsize=(9, 4), layout="constrained")
        fig.suptitle(f"{category} | Historical purchase counts")
        residual_ax.scatter(fitted, model.resid, alpha=0.65)
        residual_ax.axhline(0, color="gray", linestyle="--")
        residual_ax.set(xlabel="Fitted count", ylabel="Actual minus fitted count",
                        title="Residuals versus fitted")
        prediction_ax.scatter(actual, fitted, alpha=0.65)
        bounds = [min(actual.min(), fitted.min()), max(actual.max(), fitted.max())]
        prediction_ax.plot(bounds, bounds, color="gray", linestyle="--")
        prediction_ax.set(xlabel="Actual count", ylabel="Fitted count",
                          title="Actual versus fitted")
        fig.savefig(destination / (category.lower().replace(" ", "_") + ".png"), dpi=150)
        plt.close(fig)


def run(source, output_dir):
    inputs = read_inputs(source)
    historical = validate_activity(inputs["historical_activity"], "2026-09-01", "2027-01-01")
    january = validate_activity(inputs["january_activity"], "2027-01-01", "2027-02-01")
    finances = inputs["january_finances"][
        ["starting_available_funds_usd", "january_income_usd", "buffer_percent"]
    ].apply(pd.to_numeric)
    require(len(finances) == 1 and np.isfinite(finances).all().all()
            and finances["buffer_percent"].between(0, 100).all(), "Invalid January finances.")
    transactions, data, averages = prepare_history(inputs["historical_transactions"], historical)
    models = fit_models(data)
    diagnostics, coefficients, summaries = diagnose_models(data, models)
    forecast, period_forecast = forecast_january(
        models, january, transactions, averages, inputs["category_settings"]
    )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, table in {
        "regression_dataset": data, "average_transaction_costs": averages.reset_index(),
        "regression_diagnostics": diagnostics, "regression_coefficients": coefficients,
        "january_forecast": forecast, "january_period_forecast": period_forecast,
    }.items():
        table.to_csv(output_dir / f"{name}.csv", index=False, lineterminator="\n")
    (output_dir / "regression_summaries.txt").write_text(summaries, encoding="utf-8")
    save_plots(data, models, output_dir / "plots")
    return forecast


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Sample ZIP or directory containing the CSV files")
    parser.add_argument("--output-dir", default="outputs")
    arguments = parser.parse_args()
    result = run(arguments.source, arguments.output_dir)
    total = result.iloc[-1]["predicted_january_expenditure_usd"]
    print(f"January 2027 predicted expenditure: ${total:,.2f}")
