"""Convert monthly estimates to existing forecast observation periods."""


def suggested_activities(periods, history, fields, *, saved_schedule, commute=None, changes=None):
    """Suggest upcoming totals from covered observations and explicit upcoming plans."""
    days = int(periods.period_days.sum())
    covered = history.loc[history.covered.eq(True)]
    observed_days = covered.period_days.sum()
    totals, sources = {}, {}
    for field in fields:
        if saved_schedule:
            total, source = int(periods[field].sum()), "Sample schedule"
        elif observed_days and covered[field].gt(0).any():
            total = round(days * covered[field].sum() / observed_days)
            source = "Your recorded routine"
        else:
            total, source = int(periods[field].sum()), "No activity estimate provided"
        totals[field], sources[field] = total, source

    if commute is not None and "campus_driving_days" in totals:
        totals["campus_driving_days"] = round(days * commute / 7)
        sources["campus_driving_days"] = "Your usual campus drives per week"
    for field, change in (changes or {}).items():
        if field in totals and change:
            upper = days if field.endswith("_days") else float("inf")
            totals[field] = min(upper, max(0, totals[field] + change))
            sources[field] += " + this month’s changes"
    if "campus_driving_days" in totals and totals["campus_driving_days"] > totals["driving_days"]:
        totals["driving_days"] = totals["campus_driving_days"]
        sources["driving_days"] = "At least as many days as your campus drives"
    return totals, sources


def allocate_month(periods, totals):
    """Distribute changed totals by period length, retaining unchanged schedules."""
    result = periods.copy()
    days = result.period_days.tolist()
    for field in sorted(totals, key=lambda name: name == "campus_driving_days"):
        total = totals[field]
        limits = (result.driving_days.tolist() if field == "campus_driving_days"
                  else days if field.endswith("_days") else [total] * len(days))
        if total > sum(limits):
            raise ValueError("Days driving to campus cannot exceed all driving days." if field == "campus_driving_days"
                             else "Activity days cannot exceed the number of days in the month.")
        if result[field].sum() == total and result[field].le(limits).all():
            continue
        shares = [total * length / sum(days) for length in days]
        allocated = [0] * len(days)
        for _ in range(total):
            index = max((i for i in range(len(days)) if allocated[i] < limits[i]),
                        key=lambda i: shares[i] - allocated[i])
            allocated[index] += 1
        result[field] = allocated
    return result
