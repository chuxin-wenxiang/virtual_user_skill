"""Assess delivery lag before screening the substance of new experiences.

This aggregate-only research tool accepts clocks and indicators, never survey or
answer text. Calendar scenarios are not estimates of actual row availability.
"""
import argparse
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path

from comparison import au, require
from independent_coverage import _usable_id

FORMAT = "baseline-timing-v1"
FIELDS = {"subject", "industry", "at", "before", "has_text", "basis", "available_at", "event_at"}
OBSERVED = ("with_text", "same_date", "same_date_with_text", "verified", "unknown",
            "known_in_time", "late", "known_in_time_with_text", "event_clock",
            "baseline_before_event", "baseline_not_before_event", "unresolved_event_order")
SCENARIO = ("in_time", "in_time_with_text", "room_for_next_date", "room_for_two_dates")
HOURS = (0, 5, 6, 10, 12)


def _add(counts, prefix, fields, person):
    for item, flag in fields.items():
        if flag:
            counts[prefix + item].append(person)


def _inspect(row, counts):
    require(isinstance(row, dict) and set(row) == FIELDS, "Expected only baseline timing fields")
    person, sector, words = row["subject"], row["industry"], row["has_text"]
    require(_usable_id(person) and isinstance(sector, str) and sector in au.INDUSTRIES
            and type(words) is bool, "Check person, industry and text indicator")
    at, end = au.precise_stamp(row["at"]), au.precise_stamp(row["before"])
    require(at < end, "Invalid interval")
    event = None
    if row["event_at"] is not None:
        event = au.precise_stamp(row["event_at"])
        require(at < event < end, "Only include events inside the open interval")
    available = None
    if row["basis"] == "verified_record":
        available = au.precise_stamp(row["available_at"])
        require(at <= available, "Record cannot be available before submission")
    else:
        require(row["basis"] == "unknown" and row["available_at"] is None,
                "Unverified arrival must remain unknown")
    same = at.date() == end.date()
    known = available is not None
    early = known and available < end
    indicators = dict(
        with_text=words, same_date=same, same_date_with_text=same and words,
        verified=known, unknown=not known, known_in_time=early, late=known and not early,
        known_in_time_with_text=early and words, event_clock=event is not None,
        baseline_before_event=event is not None and known and available < event,
        baseline_not_before_event=event is not None and known and available >= event,
        unresolved_event_order=event is not None and not known)
    _add(counts, "", indicators, person)
    # Each scenario replaces all delivery times with the same hypothetical
    # next-day schedule. Never write the scenario into a record or a profile.
    for hour in HOURS:
        candidate = datetime.combine(at.date() + timedelta(days=1), time(hour), tzinfo=au.LOCAL_TZ)
        flags = dict(in_time=candidate < end, in_time_with_text=words and candidate < end,
                     room_for_next_date=words and candidate + timedelta(days=1) < end,
                     room_for_two_dates=words and candidate + timedelta(days=2) < end)
        _add(counts, f"{hour}:", flags, person)
    return (person, sector, end), (person, sector, at), (words, available)


def summarize(batch):
    require(isinstance(batch, dict) and set(batch) == {"format", "synthetic", "windows"}
            and batch["format"] == FORMAT and type(batch["synthetic"]) is bool
            and isinstance(batch["windows"], list) and batch["windows"], "Invalid timing study")
    windows, baselines = set(), {}
    counts = defaultdict(list)
    for row in batch["windows"]:
        window, baseline, evidence = _inspect(row, counts)
        require(window not in windows, "Duplicate window")
        require(baselines.setdefault(baseline, evidence) == evidence, "Conflicting baseline clocks")
        windows.add(window)

    def group(prefix, keys):
        return {key: dict(windows=len(counts[prefix + key]), people=len(set(counts[prefix + key])))
                for key in keys}

    return dict(format=FORMAT, synthetic=batch["synthetic"], model_calls=0,
                windows=len(windows), people=len({w[0] for w in windows}),
                observed=group("", OBSERVED), classifies_change=False,
                hypothetical_next_day_hours_utc_plus_8={
                    f"{h:02d}": group(f"{h}:", SCENARIO) for h in HOURS})


def demo():
    sample = dict(subject="demo-clock", industry="domestic_hotel", has_text=True,
                  at="2026-01-01T17:00:00+08:00", event_at="2026-01-02T05:00:00+08:00",
                  before="2026-01-02T09:00:00+08:00", basis="verified_record",
                  available_at="2026-01-02T06:00:00+08:00")
    return summarize(dict(format=FORMAT, synthetic=True, windows=[
        sample, dict(sample, subject="demo-unknown", basis="unknown", available_at=None)]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.manifest is None:
            result = demo()
        else:
            require(args.manifest.is_file() and not args.manifest.is_symlink(), "Expected a local file")
            result = summarize(au.read_object(args.manifest))
        print(au.canonical(result))
    except (OSError, ValueError, TypeError, OverflowError, AttributeError, KeyError, RecursionError):
        parser.error("Invalid local timing input. Verify the batch schema, identity and clocks.")


if __name__ == "__main__":
    main()
