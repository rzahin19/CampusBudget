"""Run the CampusBudget regression dashboards and optimization demonstration."""

import argparse
from pathlib import Path

import pandas as pd

from dashboards import optimization_figures, plt, regression_dashboard
from optimization import default_constraints, optimize_budget
from prediction import (
    MODELS, diagnose_models, fit_models, forecast_january, prepare_history,
    read_inputs, validate_activity,
)


FINAL_MODELS = {**MODELS, "Rideshare": ["social_events"],
                "Coffee and snacks": ["class_days"], "Dining out": ["campus_days"]}
BUFFERS = (0, 0.10, 0.15, 0.20, 0.25, 0.30)


def save_figure(figure, path):
    figure.savefig(path, dpi=300, facecolor="white")
    plt.close(figure)


def run(source, destination):
    destination = Path(destination).resolve()
    project = Path(__file__).resolve().parent
    protected = [project / folder for folder in ("outputs", "revised_outputs")]
    if any(destination.is_relative_to(path) for path in protected):
        raise ValueError("Choose a separate Phase 2 output directory.")

    inputs = read_inputs(source)
    history = validate_activity(inputs["historical_activity"], "2026-09-01", "2027-01-01")
    january = validate_activity(inputs["january_activity"], "2027-01-01", "2027-02-01")
    transactions, data, averages = prepare_history(inputs["historical_transactions"], history)
    models = fit_models(data, FINAL_MODELS)
    diagnostics, coefficients, _ = diagnose_models(data, models)
    forecast, _ = forecast_january(models, january, transactions, averages, inputs["category_settings"])
    limits, ranking = default_constraints(inputs["category_settings"])
    finance = inputs["january_finances"].iloc[0]
    funds = float(finance["starting_available_funds_usd"] + finance["january_income_usd"])
    default_buffer = float(finance["buffer_percent"]) / 100
    baseline = optimize_budget(forecast, funds, default_buffer, ranking, limits)
    if not baseline.summary["feasible"]:
        raise ValueError(baseline.summary["reason"])

    scenarios = [optimize_budget(forecast, funds, buffer, ranking, limits) for buffer in BUFFERS]
    sensitivity = pd.DataFrame(result.summary for result in scenarios)
    scenario_allocations = pd.concat([
        result.allocations.assign(buffer_fraction=result.summary["buffer_fraction"])
        for result in scenarios if result.summary["feasible"]
    ], ignore_index=True)

    changed_ranking = ranking.copy()
    entertainment, coffee = map(ranking.index, ["Entertainment", "Coffee and snacks"])
    changed_ranking[entertainment], changed_ranking[coffee] = (
        changed_ranking[coffee], changed_ranking[entertainment]
    )
    reweighted = optimize_budget(forecast, funds, default_buffer, changed_ranking, limits)
    variations = {"Default": baseline, "Swap entertainment and coffee ranks": reweighted}
    if default_buffer < 1:
        variations["One dollar higher spending cap"] = optimize_budget(
            forecast, funds + 1 / (1 - default_buffer), default_buffer, ranking, limits
        )
    assumption_changes = pd.DataFrame([
        {"scenario": name, **result.summary} for name, result in variations.items()
    ])
    assumption_allocations = pd.concat([
        result.allocations.assign(scenario=name) for name, result in variations.items()
        if result.summary["feasible"]
    ], ignore_index=True)
    ranks = {category: rank for rank, category in enumerate(ranking, 1)}
    constraints = pd.DataFrame([
        {"expense_category": category, "priority_rank": ranks.get(category),
         "priority_weight": len(ranking) + 1 - ranks[category] if category in ranks else 0,
         "minimum_usd": rule.minimum, "maximum_usd": rule.maximum,
         "maximum_reduction_fraction": rule.max_reduction, "locked_usd": rule.locked}
        for category, rule in limits.items()
    ])
    test_statistics = pd.DataFrame([
        {"expense_category": category, "f_statistic": model.fvalue, "f_test_p_value": model.f_pvalue,
         "t_statistic": model.tvalues.iloc[0], "model_df": model.df_model,
         "residual_df": model.df_resid}
        for category, model in models.items()
    ])
    dashboard_stats = diagnostics.merge(coefficients, on="expense_category").merge(
        test_statistics, on="expense_category"
    )
    dashboard_dir = destination / "regression_dashboards"
    charts_dir = destination / "optimization_charts"
    dashboard_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(exist_ok=True)
    for name, table in {
        "default_constraints": constraints, "optimized_january_budget": baseline.allocations,
        "optimization_summary": pd.DataFrame([baseline.summary]),
        "buffer_sensitivity": sensitivity, "buffer_allocations": scenario_allocations,
        "rhs_and_priority_sensitivity": assumption_changes,
        "rhs_and_priority_allocations": assumption_allocations,
        "regression_dashboard_statistics": dashboard_stats,
    }.items():
        table.to_csv(destination / f"{name}.csv", index=False, lineterminator="\n")
    for category, model in models.items():
        metrics = dashboard_stats.loc[dashboard_stats["expense_category"].eq(category)].iloc[0]
        figure = regression_dashboard(category, model, metrics.loocv_mae)
        save_figure(figure, dashboard_dir / (category.lower().replace(" ", "_") + ".png"))
    for name, figure in optimization_figures(baseline, sensitivity).items():
        save_figure(figure, charts_dir / f"{name}.png")
    return baseline


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Sample ZIP or directory containing the CSV files")
    parser.add_argument("--output-dir", default="phase2_outputs")
    arguments = parser.parse_args()
    result = run(arguments.source, arguments.output_dir)
    print(f"Optimized spending: ${result.summary['optimized_total_usd']:,.2f}")
