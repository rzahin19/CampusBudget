"""Optimize monthly allocations against predicted spending."""

from dataclasses import dataclass
from typing import Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.optimize import linprog


@dataclass(frozen=True)
class SpendingLimit:
    minimum: float | None = None
    maximum: float | None = None
    max_reduction: float | None = None
    locked: float | None = None


@dataclass
class BudgetResult:
    summary: dict
    allocations: pd.DataFrame | None = None


def default_constraints(settings):
    """Read supplied minima and fixed costs. Break priority ties by CSV order."""
    limits = {
        row.category: SpendingLimit(
            minimum=float(row.minimum_january_usd) if row.minimum_january_usd > 0 else None,
            locked=float(row.fixed_january_usd) if row.type == "fixed" else None,
        )
        for row in settings.itertuples(index=False)
    }
    flexible = settings.loc[settings["type"].ne("fixed")]
    ranking = flexible.sort_values("priority", ascending=False, kind="stable")["category"].tolist()
    return limits, ranking


def optimize_budget(
    forecast: pd.DataFrame,
    funds: float,
    buffer: float,
    ranking: Sequence[str],
    limits: Mapping[str, SpendingLimit] | None = None,
) -> BudgetResult:
    """Solve the LP. Buffer and max_reduction are fractions between zero and one."""
    if not np.isfinite(funds) or funds < 0 or not np.isfinite(buffer) or not 0 <= buffer <= 1:
        raise ValueError("Enter finite nonnegative funds and a buffer between 0% and 100%.")
    limits = dict(limits or {})
    data = forecast.loc[forecast["expense_category"].ne("Total")].set_index("expense_category")
    predicted = data["predicted_january_expenditure_usd"].astype(float)
    if (data.empty or not data.index.is_unique or data.index.hasnans
            or not np.isfinite(predicted).all() or predicted.lt(0).any()):
        raise ValueError("Supply a unique category and finite nonnegative forecast on each row.")
    if set(limits).difference(data.index):
        raise ValueError("Spending limits contain an unknown category.")
    flexible = {name for name in data.index if limits.get(name, SpendingLimit()).locked is None}
    if len(ranking) != len(flexible) or set(ranking) != flexible:
        raise ValueError("Rank every unlocked category exactly once, in priority order.")
    weights = pd.Series(dict(zip(ranking, range(len(ranking), 0, -1))), dtype=float)
    coefficients = weights.reindex(data.index, fill_value=0).to_numpy()
    cap = funds * (1 - buffer)
    summary = {
        "funds_usd": funds, "buffer_fraction": buffer, "required_reserve_usd": funds * buffer,
        "spending_cap_usd": cap, "predicted_total_usd": predicted.sum(),
        "feasible": False, "reason": "",
    }
    bounds, reduction_floors = [], []
    for name, amount in predicted.items():
        rule = limits.get(name, SpendingLimit())
        for label in ("minimum", "maximum", "max_reduction", "locked"):
            value = getattr(rule, label)
            if value is not None and (not np.isfinite(value) or value < 0):
                raise ValueError(f"{name} {label} must be finite and nonnegative.")
        if rule.max_reduction is not None and rule.max_reduction > 1:
            raise ValueError(f"{name} maximum reduction must be between 0% and 100%.")
        reduction_floor = None if rule.max_reduction is None else amount * (1 - rule.max_reduction)
        reduction_floors.append(reduction_floor)
        lower = max(0, rule.minimum or 0, reduction_floor or 0)
        upper = max(amount, rule.minimum or 0, rule.locked or 0)
        if rule.maximum is not None:
            upper = min(upper, rule.maximum)
        if rule.locked is not None:
            if rule.locked < lower or rule.locked > upper:
                summary["reason"] = (f"{name}: locked amount ${rule.locked:,.2f} is outside the "
                                     f"permitted range ${lower:,.2f}–${upper:,.2f}.")
                return BudgetResult(summary)
            lower = upper = rule.locked
        if lower > upper:
            summary["reason"] = (f"{name}: required minimum ${lower:,.2f} exceeds "
                                 f"permitted maximum ${upper:,.2f}.")
            return BudgetResult(summary)
        bounds.append((lower, upper))
    minimum_total = sum(bound[0] for bound in bounds)
    summary["minimum_feasible_spending_usd"] = minimum_total
    if minimum_total > cap + 1e-8:
        summary["reason"] = (f"Locked expenses and spending floors require ${minimum_total:,.2f}. "
                             f"The spending cap is ${cap:,.2f}, a ${minimum_total - cap:,.2f} shortfall.")
        return BudgetResult(summary)

    solved = linprog(-coefficients, A_ub=np.ones((1, len(data))), b_ub=[cap],
                     bounds=bounds, method="highs")
    summary["solver_status"] = int(solved.status)
    if not solved.success:
        summary["reason"] = solved.message
        return BudgetResult(summary)

    allocations = data[["predicted_january_expenditure_usd",
                        "historical_average_transaction_cost_usd"]].copy()
    allocations["priority_weight"] = coefficients.astype(int)
    allocations["optimized_spending_usd"] = solved.x
    savings = predicted - solved.x
    allocations["dollar_reduction_usd"] = savings
    allocations["reduction_fraction"] = savings / predicted.where(predicted.gt(0))
    costs = allocations["historical_average_transaction_cost_usd"]
    allocations["approximate_affordable_purchases"] = solved.x / costs.where(costs.gt(0))
    allocations["effective_minimum_usd"], allocations["effective_maximum_usd"] = zip(*bounds)
    binding = []
    for name, allocated, reduction_floor, (_, upper) in zip(data.index, solved.x, reduction_floors, bounds):
        rule = limits.get(name, SpendingLimit())
        active = [label for label, value in [
            ("minimum", rule.minimum), ("maximum", rule.maximum), ("fixed", rule.locked),
            ("maximum reduction", reduction_floor), ("nonnegativity", 0),
        ] if value is not None and np.isclose(allocated, value, atol=1e-7, rtol=0)]
        if (rule.locked is None and np.isclose(allocated, upper, atol=1e-7, rtol=0)
                and "maximum" not in active):
            active.append("forecast cap" if upper <= predicted[name] else "explicit-minimum cap")
        binding.append(", ".join(active))
    allocations["binding_constraints"] = binding

    spending = solved.x.sum()
    slack = max(0.0, float(solved.ineqlin.residual[0]))
    summary.update(
        feasible=True, optimized_total_usd=spending, remaining_funds_usd=funds - spending,
        total_reduction_usd=savings.sum(), budget_slack_usd=slack, budget_binding=slack <= 1e-7,
        budget_shadow_price=float(-solved.ineqlin.marginals[0]),
        weighted_reduction_objective=float(coefficients @ savings),
    )
    return BudgetResult(summary, allocations.reset_index())
