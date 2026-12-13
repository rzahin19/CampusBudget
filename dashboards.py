"""Matplotlib diagnostics for finalized one-predictor models."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import probplot


def regression_dashboard(category, model, validation_mae=None, *, dark=False, compact=False):
    """Plot the fitted relationship and residuals for an intercept or origin OLS fit."""
    names = [name for name in model.model.exog_names if name != "const"]
    primary = names[0]
    x = model.model.data.orig_exog[primary]
    predictor = primary.replace("_", " ").title()
    fitted = model.fittedvalues
    actual = model.model.endog
    residuals = model.resid
    fig, axes = plt.subplots(2, 2 if compact else 3, figsize=(12, 7) if compact else (14, 8), layout="constrained")
    mode = "OLS with intercept" if model.model.k_constant else "OLS through the origin"
    if compact:
        fit, residual, qq, prediction = axes.flat
    else:
        fig.suptitle(f"{category} | {mode}", fontsize=18, fontweight="bold")
        fit, residual, qq, distribution, prediction, summary = axes.flat

    points, line, neutral, edge = ("#46B8A5", "#E1997E", "#9CAABA", "#0F141B") if dark else (None, "#ac4b28", "#64748b", "white")
    fit.scatter(x, actual, alpha=0.6, color=points)
    endpoints = np.array([x.min(), x.max()])
    reference = model.model.data.orig_exog.mean()
    reference[primary] = 0
    fit.plot(endpoints, endpoints * model.params[primary] + reference @ model.params, color=line)
    fit.set(title="Fitted slice at other predictors’ means" if len(names) > 1 else "Observed purchases and fitted line",
            xlabel=predictor, ylabel="Purchases")

    residual.scatter(fitted, residuals, alpha=0.6, color=points)
    residual.axhline(0, color=neutral, linestyle="--")
    residual.set(title="Residuals vs. fitted", xlabel="Fitted purchases", ylabel="Residual")

    (theoretical, ordered), (slope, intercept, _) = probplot(residuals)
    qq.scatter(theoretical, ordered, alpha=0.7, color=points)
    qq.plot(theoretical, slope * theoretical + intercept, color=line)
    qq.set(title="Normal Q–Q", xlabel="Theoretical quantile", ylabel="Ordered residual")

    if not compact:
        distribution.hist(residuals, bins="auto", color=points or "#307084", edgecolor=edge)
        distribution.axvline(0, color=neutral, linestyle="--")
        distribution.set(title="Residual distribution", xlabel="Residual", ylabel="Periods")

    prediction.scatter(actual, fitted, alpha=0.6, color=points)
    bounds = [min(0, actual.min(), fitted.min()), max(actual.max(), fitted.max())]
    prediction.plot(bounds, bounds, color=neutral, linestyle="--")
    prediction.set(title="Actual vs. fitted", xlabel="Actual purchases", ylabel="Fitted purchases")

    if compact:
        return fig

    summary.set_axis_off()
    summary.set_title("Regression statistics", loc="left")
    baseline = "Centered" if model.model.k_constant else "Uncentered"
    score = f"Validation MAE {validation_mae:.3f}\n" if validation_mae is not None else ""
    statistics = (
        f"Observations              {int(model.nobs):>10d}\n"
        f"{baseline} R²             {model.rsquared:>10.3f}\n"
        f"{baseline} adjusted R²    {model.rsquared_adj:>10.3f}\n"
        f"RMSE                      {np.sqrt(np.mean(residuals ** 2)):>10.3f}\n"
        f"{score}"
        f"F({model.df_model:.0f}, {model.df_resid:.0f})                    {model.fvalue:>10.3f}\n"
        f"F-test p                  {model.f_pvalue:>10.3g}\n\n"
        "Term: estimate (SE); t-test p\n"
        + "\n".join(f"{name}: {model.params[name]:.3f} ({model.bse[name]:.3f}); {model.pvalues[name]:.3g}"
                    for name in model.params.index)
    )
    summary.text(0, 0.96, statistics, va="top", family="DejaVu Sans Mono", fontsize=10)
    return fig


def optimization_figures(result, sensitivity):
    """Return Matplotlib figures for a feasible default result and solved scenarios."""
    return {**allocation_figures(result), **sensitivity_figures(sensitivity)}


def allocation_figures(result):
    allocations = result.allocations
    labels = allocations["expense_category"]
    positions = np.arange(len(labels))
    charts = {}

    fig, ax = plt.subplots(figsize=(9, 8), layout="constrained")
    ax.barh(positions - 0.18, allocations["predicted_january_expenditure_usd"],
            height=0.34, color="#b3ced7", label="Predicted")
    ax.barh(positions + 0.18, allocations["optimized_spending_usd"],
            height=0.34, color="#286779", label="Optimized")
    ax.set(yticks=positions, yticklabels=labels, title="Spending by category", xlabel="USD")
    ax.invert_yaxis()
    ax.legend()
    charts["predicted_vs_optimized"] = fig

    fig, ax = plt.subplots(figsize=(8, 3), layout="constrained")
    start = 0
    for label, amount, color in [
        ("Spending", result.summary["optimized_total_usd"], "#286779"),
        ("Required reserve", result.summary["required_reserve_usd"], "#dc9955"),
        ("Uncommitted funds", result.summary["budget_slack_usd"], "#cdd5dc"),
    ]:
        if amount > 1e-7:
            ax.barh([0], [amount], left=start, color=color, label=f"{label} (${amount:,.2f})")
            start += amount
    ax.set(title="Monthly funds allocation", xlabel="USD", yticks=[])
    if start > 0:
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncols=2)
    charts["funds_allocation"] = fig
    return charts


def sensitivity_figures(sensitivity):
    sensitivity = sensitivity.reindex(columns=[
        "buffer_fraction", "feasible", "spending_cap_usd", "optimized_total_usd",
        "minimum_feasible_spending_usd", "budget_shadow_price",
    ])
    charts = {}
    x = sensitivity["buffer_fraction"] * 100
    feasible = sensitivity["feasible"]
    fig, ax = plt.subplots(figsize=(8, 5), layout="constrained")
    ax.plot(x, sensitivity["spending_cap_usd"], "o--", color="#64748b", label="Spending cap")
    ax.plot(x[feasible], sensitivity.loc[feasible, "optimized_total_usd"],
            "s-", color="#286779", label="Optimized spending")
    ax.plot(x, sensitivity["minimum_feasible_spending_usd"], ":", color="#ac4b28", label="Spending floor")
    if (~feasible).any():
        ax.scatter(x[~feasible], sensitivity.loc[~feasible, "spending_cap_usd"],
                   marker="x", color="#ac4b28", label="Infeasible")
    ax.set(title="Financial buffer sensitivity", xlabel="Buffer (%)", ylabel="USD", xticks=x)
    ax.legend()
    charts["buffer_sensitivity"] = fig

    fig, ax = plt.subplots(figsize=(8, 5), layout="constrained")
    ax.scatter(x[feasible], sensitivity.loc[feasible, "budget_shadow_price"], color="#286779")
    ax.set(title="Budget shadow price at each solved scenario", xlabel="Buffer (%)",
           ylabel="Weighted reduction avoided per extra dollar of spending cap", xticks=x)
    charts["shadow_price_sensitivity"] = fig
    return charts
