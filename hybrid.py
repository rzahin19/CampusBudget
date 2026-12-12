"""Time-ordered selection of simple student spending forecasts."""
from dataclasses import dataclass
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson, jarque_bera

PROFILE_OPTIONS = {
    "Living arrangement": ("On-campus housing", "Off-campus housing", "Living with family"),
    "Primary transportation": ("Walking or biking", "Personal vehicle", "Public transportation", "Combination of methods"),
    "Meal plan": ("Full university meal plan", "Partial meal plan", "No meal plan"),
}
EXTRA_ACTIVITY = ("independent_days", "work_days", "driving_days", "campus_driving_days")
PRIMARY_ACTIVITY = ("independent_days", "class_days", "work_days", "social_events")
PAIRS = {
    "Groceries": ("independent_days",),
    "Dining out": ("social_events", "class_days", "work_days"),
    "Coffee and snacks": ("class_days", "work_days"),
    "Gas": ("driving_days",),
    "Rideshare": ("social_events",),
    "Parking": ("campus_driving_days",),
    "Entertainment": ("social_events",),
    "Personal care": ("independent_days",),
    "Laundry": ("independent_days",),
}


def activity_fields(student):
    profile = student.get("profile", {})
    transportation = profile.get("Primary transportation")
    driving = transportation in ("Personal vehicle", "Combination of methods") or student.get("show_driving")
    custom = tuple(value for value in student["custom"].values() if value and value != "exam_days")
    return tuple(dict.fromkeys((*PRIMARY_ACTIVITY, *(EXTRA_ACTIVITY[-2:] if driving else ()), *custom)))


@dataclass(frozen=True)
class Candidate:
    method: str
    predictors: tuple = ()

    @property
    def name(self):
        return " · ".join((self.method, *self.predictors))


AVERAGE = Candidate("Historical average")


def options(category, student):
    if category in student["custom"]:
        custom = student["custom"][category]
        predictors = (custom,) if custom else ()
    else:
        predictors = PAIRS.get(category, ())
    allowed = activity_fields(student)
    predictors = tuple(p for p in predictors if p not in EXTRA_ACTIVITY[-2:] or p in allowed)
    result = [AVERAGE]
    for predictor in predictors:
        result.append(Candidate("OLS with intercept", (predictor,)))
        result.append(Candidate("Activity-adjusted rate", (predictor,)))
        # A commute parking payment or own-vehicle fuel purchase requires vehicle use.
        if category in ("Gas", "Parking"):
            result.append(Candidate("OLS through origin", (predictor,)))
    if len(predictors) > 1:
        from itertools import combinations
        result.extend(Candidate("OLS with intercept", pair) for pair in combinations(predictors, 2))
    return result


def design(frame, candidate):
    x = frame[list(candidate.predictors)].astype(float)
    return x if candidate.method == "OLS through origin" else sm.add_constant(x, has_constant="add")


def fit_ols(frame, category, candidate):
    x = design(frame, candidate)
    if (len(frame) < 8 or frame[category].gt(0).sum() < 5 or
            any(frame[p].nunique() < 3 for p in candidate.predictors) or
            np.linalg.matrix_rank(x) < x.shape[1]):
        return None
    return sm.OLS(frame[category], x, hasconst=candidate.method != "OLS through origin").fit()


def predict(train, target, category, candidate):
    """All rates and slopes use only the supplied training periods."""
    if candidate.method.startswith("OLS"):
        fitted = fit_ols(train, category, candidate)
        return None if fitted is None else fitted.predict(design(target, candidate)).clip(lower=0)
    pooled = train[category].sum() / train.period_days.sum()
    if candidate == AVERAGE:
        return target.period_days * pooled
    predictor = candidate.predictors[0]
    active = train[predictor].gt(0)
    rates = {state: train.loc[active == state, category].sum() / train.loc[active == state, "period_days"].sum()
             for state in (False, True) if (active == state).sum() >= 3}
    return target.period_days * target[predictor].gt(0).map(rates).fillna(pooled)


def scores(actual, predicted):
    errors = np.asarray(actual) - np.asarray(predicted)
    return float(np.abs(errors).mean()), float(np.sqrt(np.mean(errors ** 2)))


def statistics(model, candidate):
    if model is None:
        return {}
    names = list(candidate.predictors)
    x = model.model.data.orig_exog[names]
    auxiliary = sm.add_constant(x, has_constant="add")
    vifs = {name: variance_inflation_factor(auxiliary.to_numpy(), i + 1)
            for i, name in enumerate(names) if len(names) > 1}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        bp = het_breuschpagan(model.resid, auxiliary)[1]
        jb = jarque_bera(model.resid)[1]
    residual = model.get_influence().resid_studentized_internal
    centered = bool(model.model.k_constant)
    flags = []
    if np.any(np.abs(residual) > 2):
        flags.append("large studentized residual")
    if bp < .05:
        flags.append("unequal variance screen")
    if jb < .05:
        flags.append("residual shape screen")
    return {
        "n": int(model.nobs), "f_p": model.f_pvalue,
        "r2_centered": model.rsquared if centered else np.nan,
        "adjusted_r2_centered": model.rsquared_adj if centered else np.nan,
        "r2_uncentered": model.rsquared if not centered else np.nan,
        "adjusted_r2_uncentered": model.rsquared_adj if not centered else np.nan,
        "in_sample_rmse": np.sqrt(np.mean(model.resid ** 2)),
        "coefficients": "; ".join(f"{key}={value:.6g}" for key, value in model.params.items()),
        "p_values": "; ".join(f"{key}={value:.6g}" for key, value in model.pvalues.items()),
        "vifs": "; ".join(f"{key}={value:.6g}" for key, value in vifs.items()),
        "max_vif": max(vifs.values(), default=1.0),
        "breusch_pagan_p": bp, "jarque_bera_p": jb,
        "durbin_watson": durbin_watson(model.resid), "review_flags": "; ".join(flags),
    }


def choose(development, category, candidates):
    """Use expanding windows on development history alone."""
    rows = []
    folds = range(max(8, len(development) - 8), len(development))
    for candidate in candidates:
        predictions = []
        for i in folds:
            result = predict(development.iloc[:i], development.iloc[i:i + 1], category, candidate)
            if result is not None:
                predictions.append(result.iloc[0])
        summary = {}
        reason = ""
        if candidate.method.startswith("OLS"):
            fitted = fit_ols(development, category, candidate)
            summary = statistics(fitted, candidate)
            if fitted is None:
                reason = "Insufficient purchases or predictor variation"
            elif not (fitted.f_pvalue < .05 and fitted.pvalues[list(candidate.predictors)].lt(.05).all()):
                reason = "F-test or slope t-test did not pass 5%"
            elif fitted.params[list(candidate.predictors)].le(0).any():
                reason = "Nonpositive slope"
            elif summary["max_vif"] > 8:
                reason = "VIF above 8"
            elif min(summary["breusch_pagan_p"], summary["jarque_bera_p"]) < .01:
                reason = "Strong residual warning"
        if candidate != AVERAGE and (len(folds) < 4 or len(predictions) != len(folds)):
            reason = reason or "Too few common chronological validation periods"
        if candidate.method == "Activity-adjusted rate" and development[candidate.predictors[0]].gt(0).nunique() < 2:
            reason = "Only one activity state observed"
        mae, rmse = scores(development[category].iloc[list(folds)], predictions) if (
            predictions and len(predictions) == len(folds)) else (np.nan, np.nan)
        rows.append(dict(category=category, candidate=candidate.name, validation_periods=len(predictions),
                         validation_mae=mae, validation_rmse=rmse, reason=reason, **summary))
    base = rows[0]
    chosen = 0
    for i in sorted(range(1, len(rows)), key=lambda j: (len(candidates[j].predictors),
                    {"Activity-adjusted rate": 0, "OLS through origin": 1, "OLS with intercept": 2}[candidates[j].method])):
        row = rows[i]
        incumbent = rows[chosen]
        if not row["reason"]:
            if (row["validation_mae"] < .95 * base["validation_mae"]
                    and row["validation_rmse"] <= base["validation_rmse"]
                    and row["validation_mae"] < .95 * incumbent["validation_mae"]
                    and row["validation_rmse"] <= incumbent["validation_rmse"]):
                chosen = i
            else:
                row["reason"] = "No clear MAE gain without a worse RMSE versus benchmark or simpler leader"
    for i, row in enumerate(rows):
        row["selected"] = i == chosen
        if i != chosen and not row["reason"]:
            row["reason"] = "Superseded by a candidate with a further validation gain"
    return candidates[chosen], rows
