"""Convert monthly estimates to existing forecast observation periods."""


def allocate_month(periods, totals):
    """Distribute changed totals by period length, retaining unchanged schedules."""
    result = periods.copy()
    days = result.period_days.tolist()
    for field, total in totals.items():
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
