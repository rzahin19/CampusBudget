"""Optional calendar context, historical matching and release fixtures."""
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parent / "release_data"
EVENT_TYPES = ("Academic", "Professional", "Dining", "Paid recreation", "Routine", "Employment", "Breaks and travel")
EVENT_COLUMNS = ("title", "category", "start", "location", "walk_minutes", "distance_miles", "travel_mode")
TRAVEL_MODES = ("", "Driving", "Walking", "Transit", "Biking", "Rideshare")
ACADEMIC_PHASES = ("Early semester", "Middle semester", "Late semester", "Academic break", "Summer", "Examinations")
MATCH_TYPES = {"Dining out": ("Dining", "Paid recreation"), "Coffee and snacks": ("Academic", "Dining", "Professional"),
               "Rideshare": ("Paid recreation", "Dining", "Professional", "Breaks and travel"),
               "Entertainment": ("Paid recreation",), "Gas": ("Routine", "Employment", "Academic"),
               "Parking": ("Academic", "Employment", "Paid recreation")}


def from_csv(payload):
    try:
        return pd.read_csv(BytesIO(payload), encoding="utf-8-sig", dtype=str).fillna("")
    except (UnicodeError, ValueError):
        raise ValueError("Provide a comma-separated UTF-8 file with the template headers.") from None


def events_from_frame(raw):
    required = {"title", "category", "start", "location"}
    if not required.issubset(raw.columns):
        raise ValueError("Calendar rows need title, category, start and location columns.")
    events = raw.reindex(columns=EVENT_COLUMNS).copy()
    events["title"] = events.title.fillna("").astype(str).str.strip()
    events["category"] = events.category.fillna("").astype(str).str.strip()
    events["location"] = events.location.fillna("").astype(str).str.strip()
    events["start"] = pd.to_datetime(events.start, format="mixed", errors="coerce")
    if (not pd.api.types.is_datetime64_any_dtype(events.start)
            or getattr(events.start.dt, "tz", None) is not None):
        raise ValueError("Use local dates and times without time-zone offsets.")
    if events.start.isna().any() or events.title.eq("").any() or not events.category.isin(EVENT_TYPES).all():
        raise ValueError("Each event needs a title, valid start, and a category listed in the template.")
    for field in ("walk_minutes", "distance_miles"):
        provided = events[field].notna() & events[field].astype(str).str.strip().ne("")
        values = pd.to_numeric(events[field], errors="coerce")
        if (provided & (~np.isfinite(values) | values.lt(0))).any():
            raise ValueError("Walking time and travel distance must be nonnegative numbers or blank.")
        events[field] = values
    events["travel_mode"] = events.travel_mode.fillna("").astype(str).str.strip()
    if not events.travel_mode.isin(TRAVEL_MODES).all():
        raise ValueError("Travel mode must be Driving, Walking, Transit, Biking, Rideshare, or blank.")
    return events.sort_values("start").drop_duplicates().reset_index(drop=True)


def academic_from_frame(raw):
    if not {"start", "end", "phase"}.issubset(raw.columns):
        raise ValueError("Academic calendar rows need start, end and phase columns.")
    result = raw[["start","end","phase"]].copy()
    for field in ("start","end"):
        result[field] = pd.to_datetime(result[field], errors="coerce",format="mixed")
        if (not pd.api.types.is_datetime64_any_dtype(result[field])
                or getattr(result[field].dt, "tz", None) is not None):
            raise ValueError("Use local dates without time-zone offsets.")
        result[field] = result[field].dt.normalize()
    if result[["start","end"]].isna().any().any() or result.start.gt(result.end).any() or not result.phase.isin(ACADEMIC_PHASES).all():
        raise ValueError("Each academic interval needs valid dates and a phase listed in the template.")
    return result.reset_index(drop=True)


def semester_dates(start, end):
    dates = pd.date_range(start, end)
    if len(dates) < 3:
        raise ValueError("Enter a semester with at least three days.")
    blocks = np.array_split(dates.to_numpy(), 3)
    return academic_from_frame(pd.DataFrame([(b[0],b[-1],label) for b,label in zip(blocks,ACADEMIC_PHASES)],
                                            columns=["start","end","phase"]))


def academic_context(calendar, start, end):
    days = pd.date_range(start, end, inclusive="left")
    if calendar.empty:
        return {}
    phase = pd.Series("",index=days)
    for label in ACADEMIC_PHASES[:5]:
        for row in calendar[calendar.phase.eq(label)].itertuples():
            phase.loc[(days>=row.start)&(days<=row.end)] = label
    result = phase[phase.ne("")].value_counts().to_dict()
    exams = pd.Series(False,index=days)
    for row in calendar[calendar.phase.eq("Examinations")].itertuples():
        exams |= (days>=row.start)&(days<=row.end)
    if exams.any():
        result["Examinations"] = int(exams.sum())
    return result


def import_activities(periods, events):
    """Replace only observed event-derived fields for weeks within the event file's date span."""
    output = periods.copy()
    if events.empty:
        return output
    first, last = events.start.min().normalize(), events.start.max().normalize()
    for i,row in output.iterrows():
        start = pd.Timestamp(row.period_start)
        end = start+pd.to_timedelta(row.period_days,unit="D")
        if start > last or end <= first:
            continue
        subset = events[events.start.ge(start)&events.start.lt(end)]
        def unique_days(mask):
            return subset.loc[mask,"start"].dt.normalize().nunique()
        academic = subset.category.eq("Academic")
        driving = subset.travel_mode.eq("Driving")
        mapping = dict(class_days=unique_days(academic), work_days=unique_days(subset.category.eq("Employment")),
                       social_events=int(subset.category.isin(("Dining","Paid recreation")).sum()))
        if subset.travel_mode.ne("").any():
            mapping.update(driving_days=unique_days(driving),
                           campus_driving_days=unique_days(driving & subset.location.str.contains("campus",case=False)))
        for field,value in mapping.items():
            output.at[i,field]=value
    return output


def historical_matches(transactions, events, cutoff):
    # Bank imports may supply a separate local time or location. Date-only imports stay date-only.
    if transactions.empty or events.empty:
        return pd.DataFrame()
    records=[]
    ordered=events[events.start.lt(pd.Timestamp(cutoff))].assign(day=lambda e:e.start.dt.normalize())
    candidates_by_day = {day: frame for day,frame in ordered.groupby("day")}
    for tx in transactions.itertuples():
        day=pd.Timestamp(tx.date).normalize()
        allowed=MATCH_TYPES.get(tx.category)
        if not allowed or day>=pd.Timestamp(cutoff) or any(
                name in str(tx.description).lower() for name in ("doordash","uber eats","instacart")):
            continue
        candidates=candidates_by_day.get(day)
        if candidates is None:
            continue
        candidates=candidates[candidates.category.isin(allowed)]
        area = getattr(tx,"merchant_location",None)
        clock = getattr(tx,"transaction_time",None)
        if pd.notna(area) and str(area).strip():
            aligned=candidates[candidates.location.str.casefold().eq(str(area).strip().casefold())]
            if not aligned.empty:candidates=aligned
        if pd.notna(clock) and str(clock).strip():
            posted=pd.to_datetime(f"{day.date()} {clock}",errors="coerce")
            if pd.notna(posted):
                candidates=candidates[(candidates.start-posted).abs()<=pd.Timedelta(hours=3)]
        if len(candidates)!=1:
            continue
        event=candidates.iloc[0]
        records.append(dict(category=tx.category,amount_usd=tx.amount_usd,event_category=event.category,
                            start=event.start,walk_minutes=event.walk_minutes,evidence="Same-day plausible association"))
    return pd.DataFrame(records)


def benchmark():
    return pd.read_csv(DATA/"population_benchmarks.csv")


def merchant_facts(tx):
    frame=tx.copy()
    descriptions=frame.description.fillna("").str.casefold()
    frame["delivery"]=descriptions.str.contains(r"instacart|shipt|grocery delivery",regex=True)
    frame["merchant"]=descriptions.str.replace(r"\s+"," ",regex=True).str.strip()
    return frame
