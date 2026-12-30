"""Estimate delay beyond FIFO capacity using only observations known at shift opening."""

import random
from collections import defaultdict
from datetime import date, datetime, time
from heapq import heapreplace
from statistics import fmean, median


def matched_delay(rows, target):
    """Regularize a weekday estimate with the typical delay of recent shifts."""
    day = date.fromisoformat(target["day"]).weekday()
    weekdays = [r for r in rows if date.fromisoformat(r["day"]).weekday() == day]
    typical = median(r["residual"] for r in rows[-30:])
    if not weekdays:
        return max(0, typical)

    # Use only the closest prior volumes. Two ordinary shifts shrink outliers
    # in a short weekday history without eliminating the weekly pattern.
    def distance(row):
        return abs(row["count"] - target["count"]) + abs(
            row["opening"] - target["opening"]
        )

    weekdays.reverse()
    peers = sorted(weekdays, key=distance)[:5]
    return max(
        0,
        (len(peers) * median(r["residual"] for r in peers) + 2 * typical)
        / (len(peers) + 2),
    )


def _manual_mean(payload, staff, volume, weights, fit):
    """Single-task FIFO screen only. The SDK remains the source of execution events."""
    rng = random.Random(payload.seed)
    arrivals = []
    for _ in range(volume):
        remaining = rng.random() * sum(weights)
        rng.random()
        rng.random()
        for i, w in enumerate(weights):
            if remaining < w:
                arrivals.append(60 * (i + remaining / w))
                break
            remaining -= w
    minutes = fit["service_minutes"]
    workers = [fit["opening_queue"] * minutes / staff] * staff
    elapsed = []
    for at in sorted(arrivals):
        done = max(workers[0], at + fit["unexplained_minutes"]) + minutes
        heapreplace(workers, done)
        elapsed.append(done - at)
    return fmean(elapsed)


def select_reference(payload, staff):
    """Compare methods on earlier, fully observed shifts without using today's labels."""
    day = payload.validation_day
    batches = defaultdict(list)
    for row in payload.records:
        if (
            row.arrived.date() < day
            and payload.start_hour <= row.arrived.hour < payload.end_hour
        ):
            batches[row.arrived.date()].append(row)
    losses = {k: [] for k in ("historical_mean", "adaptive", "weekday")}
    within_limit = dict.fromkeys(losses, 0)
    days = []
    for date_ in sorted(batches)[-12:]:
        held = batches[date_]
        if not all(r.finished.astimezone(r.arrived.tzinfo).date() < day for r in held):
            continue
        history = [
            r
            for d, rows in batches.items()
            if d < date_
            for r in rows
            if r.finished.astimezone(r.arrived.tzinfo).date() < date_
        ]
        if not history:
            continue
        weights = [0] * (payload.end_hour - payload.start_hour)
        for r in history:
            weights[r.arrived.hour - payload.start_hour] += 1
        try:
            trial = payload.model_copy(
                update={"validation_day": date_, "method": "weekday"}
            )
            fitted = estimate_wait(trial, staff, 0)
        except ValueError:
            continue
        forecasts = {
            "historical_mean": fmean(
                (r.finished - r.arrived).total_seconds() / 60 for r in history
            )
        }
        for method in ("adaptive", "weekday"):
            run = (
                fitted
                if method == "weekday"
                else estimate_wait(
                    trial.model_copy(update={"method": method}), staff, 0
                )
            )
            forecasts[method] = _manual_mean(payload, staff, len(held), weights, run)
        actual = fmean((r.finished - r.arrived).total_seconds() / 60 for r in held)
        for method, forecast in forecasts.items():
            error = abs(forecast - actual)
            losses[method].append(error)
            within_limit[method] += int(error / actual <= payload.max_relative_error)
        days.append(str(date_))
    if len(days) < 5:
        raise ValueError("至少需要五个可向前验证的完整日期，请先补充历史记录")
    scores = {k: round(fmean(v), 4) for k, v in losses.items()}
    chosen = min(scores, key=scores.get)
    simulated = min(("adaptive", "weekday"), key=scores.get)
    return {
        "comparison_days": days,
        "daily_mae": scores,
        "within_limit": within_limit,
        "reference": chosen,
        "simulation": simulated,
    }


def estimate_wait(payload, staff, duration):
    """Estimate residual waiting after a FIFO replay. Censor open records at shift start."""
    cohorts = defaultdict(list)
    for row in payload.records:
        if (
            row.arrived.date() < payload.validation_day
            and payload.start_hour <= row.arrived.hour < payload.end_hour
        ):
            cohorts[row.arrived.date()].append(row)
    if len(cohorts) < 5 or not staff or staff > 20000:
        raise ValueError("请提供至少五天同岗位历史和有效的参照人数")
    tz = cohorts[max(cohorts)][0].arrived.tzinfo
    cutoff = datetime.combine(payload.validation_day, time(payload.start_hour), tz)

    def backlog(start):
        # Only membership in the opening queue is visible, not future start times.
        return sum(
            r.arrived < start <= r.started for batch in cohorts.values() for r in batch
        )

    if any(
        r.task_type != next(iter(cohorts.values()))[0].task_type
        for batch in cohorts.values()
        for r in batch
    ):
        raise ValueError("不能将其他任务的积压计入单任务校准")
    recent = []
    adaptive = payload.method in {"adaptive", "weekday"}
    days = sorted(cohorts)[-50 if adaptive else -5 :]
    completed = {}
    for day in days:
        rows = cohorts[day]
        if all(r.finished < cutoff for r in rows):
            completed[day] = fmean(
                (r.finished - r.started).total_seconds() / 60 for r in rows
            )
    if adaptive and len(completed) < 20:
        raise ValueError("滚动选模需要至少二十个有完整记录的工作日")
    for day in days:
        rows = sorted(cohorts[day], key=lambda r: r.arrived)
        start = datetime.combine(day, time(payload.start_hour), rows[0].arrived.tzinfo)
        opening = backlog(start)
        if adaptive and day not in completed:
            continue
        service = completed[day] if adaptive else duration
        slots = [opening * service / staff] * staff
        observed, modeled = [], []
        for row in rows:
            arrival = (row.arrived - start).total_seconds() / 60
            begin = max(arrival, slots[0])
            heapreplace(slots, begin + service)
            observed.append(
                (min(row.started, cutoff) - row.arrived).total_seconds() / 60
            )
            modeled.append(begin - arrival)
        recent.append(
            {
                "day": str(day),
                "count": len(rows),
                "opening": opening,
                "unfinished": sum(r.started >= cutoff for r in rows),
                "residual": round(fmean(observed) - fmean(modeled), 6),
            }
        )
    if adaptive:
        # Pick a predictor on past shifts only. A fold may not see outcomes that
        # were still pending at that fold's opening time.
        def predict(known, target):
            # Stable sorting prefers more recent shifts when distances tie.
            recent_first = list(reversed(known[-30:]))
            peers = sorted(
                recent_first,
                key=lambda x: (
                    abs(x["count"] - target["count"])
                    + abs(x["opening"] - target["opening"])
                ),
            )
            return {
                "continuous": 0,
                "recent": median(x["residual"] for x in known[-5:]),
                "typical": median(x["residual"] for x in known[-30:]),
                "similar": median(x["residual"] for x in peers[:7]),
            }

        losses = defaultdict(list)
        for i in range(len(recent) - 10, len(recent)):
            start = datetime.combine(
                date.fromisoformat(recent[i]["day"]), time(payload.start_hour), tz
            )
            known = [
                x
                for x in recent[:i]
                if all(
                    r.finished < start for r in cohorts[date.fromisoformat(x["day"])]
                )
            ]
            if len(known) < 5:
                continue
            forecasts = predict(known, recent[i])
            if payload.method == "weekday":
                forecasts["weekday"] = matched_delay(known, recent[i])
            for method, forecast in forecasts.items():
                losses[method].append(abs(max(0, forecast) - recent[i]["residual"]))
        if not losses or len(losses["continuous"]) < 5:
            raise ValueError("独立验证天数不足，请补充连续台账")
        scores = {k: round(fmean(v), 3) for k, v in losses.items()}
        selected = (
            "weekday" if payload.method == "weekday" else min(scores, key=scores.get)
        )
        opening = backlog(cutoff)
        volume = sum(
            r.arrived.date() == payload.validation_day
            and payload.start_hour <= r.arrived.hour < payload.end_hour
            for r in payload.records
        )
        target = {
            "day": str(payload.validation_day),
            "opening": opening,
            "count": volume,
        }
        lag = (
            matched_delay(recent, target)
            if selected == "weekday"
            else predict(recent, target)[selected]
        )
        return {
            "opening_queue": opening,
            "unexplained_minutes": max(0, lag),
            "service_minutes": median(list(completed.values())[-30:]),
            "selected": selected,
            "residual_mae": scores,
            "folds": len(losses[selected]),
            "past_delay_error_minutes": sorted(losses[selected])[
                int(0.8 * (len(losses[selected]) - 1))
            ],
        }
    # Five previous shifts. Halve the weight every two shifts to track changes in demand.
    weights = [2 ** ((i - 4) / 2) for i in range(5)]
    lag = max(
        0,
        sum(w * r["residual"] for w, r in zip(weights, recent, strict=True))
        / sum(weights),
    )
    return {
        "recent": recent,
        "opening_queue": backlog(cutoff),
        "unexplained_minutes": round(lag, 6),
    }
