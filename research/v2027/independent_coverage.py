"""Offline screening for a later experience, an attributable statement and a comparable baseline.

This research utility consumes pre-cutoff material only. It cannot authenticate an
upstream identity or turn an observed difference into an attitude change.
"""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re

from comparison import au, require
import independent_history as history
import personal_memory as memory


FORMAT = "timed-coverage-v1"
DEMO = history.ROOT / "examples"
CATEGORIES = (
    "baseline_text", "event", "later_quote", "response_only", "linked",
    "baseline_and_link", "same_context", "new_wording", "same_baseline_order",
    "other_order", "multiple_submissions", "ambiguous_turn", "ambiguous_time", "needs_source_check",
    "reviewable",
)


def precise_turn(start, end, turns, question, answer):
    """Require a single complete adjacent exchange. Never repair order by sorting."""
    lo, hi = au.precise_stamp(start), au.precise_stamp(end)
    require(lo < hi and isinstance(turns, list) and turns, "Check call interval and turns")
    require(all(isinstance(s, str) and s.strip() for s in (question, answer)), "Missing transcript excerpt")
    indexed = []
    for turn in turns:
        require(isinstance(turn, dict) and set(turn) == {"at", "speaker", "text"}
                and turn["speaker"] in ("interviewer", "respondent")
                and isinstance(turn["text"], str) and turn["text"].strip(), "Invalid turn")
        at = au.precise_stamp(turn["at"])
        if not lo <= at <= hi or (indexed and at <= indexed[-1][0]):
            return False
        indexed.append((at, turn["speaker"], turn["text"]))
    qs = [i for i, (_, s, t) in enumerate(indexed) if s == "interviewer" and t == question]
    ans = [i for i, (_, s, t) in enumerate(indexed) if s == "respondent" and t == answer]
    return len(qs) == len(ans) == 1 and ans[0] == qs[0] + 1


def _upstream(row, checks, cutoff):
    """Audit only a visible quote. Missing evidence is a reason to hold it back."""
    audit = checks.get(row["key"])
    if audit is None or audit == {}:
        return {"needs_source_check"}
    fields = {"author", "original", "first_seen", "context_checked"}
    channel = row["source"]
    if channel == "interview":
        fields.add("transcript")
    if channel == "followup_survey":
        fields |= {"invitation", "answer_id", "open_text"}
    if channel == "review":
        fields.add("review_match")
    if row.get("event") is not None:
        fields.add("event_match")
    require(isinstance(audit, dict) and set(audit) == fields, "Unexpected or missing source checks")
    flags = set()
    for k in fields - {"transcript", "invitation", "answer_id"}:
        if audit[k] is not True:
            flags.add("needs_source_check")
    if channel == "interview":
        t = audit["transcript"]
        require(isinstance(t, dict) and set(t) == {"start", "end", "turns", "question", "verified"},
                "Missing turn details")
        # Require the whole recording to be available by the stated transcript clock.
        # Never inspect a call that ends at or beyond the horizon.
        end = au.precise_stamp(t["end"])
        if end >= cutoff or end > row["available_at"]:
            return flags | {"ambiguous_turn"}
        ok = precise_turn(t["start"], t["end"], t["turns"], t["question"], row["text"])
        if not ok or t["verified"] is not True or not any(
                turn["speaker"] == "respondent" and turn["text"] == row["text"]
                and au.precise_stamp(turn["at"]) == row["at"] for turn in t["turns"]):
            flags.add("ambiguous_turn")
    return flags


def _usable_id(v):
    return (isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", v) is not None
            and not re.fullmatch(r"[0-9]+[eE][+-]?[0-9]+", v))


def _flags(rows, checks, cutoff):
    flags = {}
    invitations = defaultdict(set)
    answer_ids = defaultdict(set)
    surveys = set()
    incomplete = False
    for row in rows:
        key = row["key"]
        flags[key] = set()
        bad_key = any(not _usable_id(row[k]) for k in ("key", "subject", "order")
                      if row[k] is not None)
        if bad_key:
            flags[key].add("needs_source_check")
        if row["kind"] == "event":
            status = checks.get(key)
            if not (isinstance(status, dict) and set(status) == {"occurred", "original", "first_seen"}
                    and all(v is True for v in status.values())):
                flags[key].add("needs_source_check")
            continue
        flags[key].update(_upstream(row, checks, cutoff))
        if row["source"] == "followup_survey":
            surveys.add(key)
            if not checks.get(key):
                incomplete = True
                continue
            inv, record = (checks[key][k] for k in ("invitation", "answer_id"))
            for value, index in ((inv, invitations), (record, answer_ids)):
                if _usable_id(value):
                    index[value].add(key)
                else:
                    incomplete = True
                    flags[key].add("needs_source_check")
    if incomplete:
        for key in surveys:
            flags[key].add("needs_source_check")
    for group in (*invitations.values(), *answer_ids.values()):
        if len(group) > 1:
            for key in group:
                flags[key].add("multiple_submissions")
    return flags


def _inspect(archive, subject, industry, before, packet, checks):
    """Temporally ordered same-chain indicators, independent of target values."""
    require(isinstance(checks, dict), "Expected independent source checks")
    report, _ = history.reconcile(archive, subject, industry, before, packet)
    last, end = au.precise_stamp(report["baseline"]), au.precise_stamp(before)
    visible = history.visible(packet, archive, subject, industry, end)
    rows = [dict(r, at=au.precise_stamp(r["at"]), available_at=au.precise_stamp(r["available_at"]))
            for r in visible]
    flags = _flags(rows, checks, end)
    baseline = [r for r in rows if r["kind"] == "quote" and r["at"] == last]
    later = [r for r in rows if r["kind"] == "quote" and r["at"] > last]
    events = [r for r in rows if r["kind"] == "event"]
    signals = set().union(*flags.values())
    for label, items in (("baseline_text", baseline), ("event", events), ("later_quote", later)):
        if items:
            signals.add(label)
    earlier_words = {memory.literal(r["text"]) for r in rows
                     if r["kind"] == "quote" and r["at"] <= last}
    by_clock = Counter((r["context"], r["at"]) for r in (*baseline, *later))
    # visible() orders by occurrence time, independently of the input file.
    # A later copy of an unlinked answer cannot acquire novelty via an event.
    for item in later:
        literal = memory.literal(item["text"])
        fresh = literal not in earlier_words
        earlier_words.add(literal)
        if item["order"] is None:
            signals.add("response_only")
        if not item["event"]:
            continue
        # Reconciliation already requires an earlier event, the same order,
        # the same person and no look-ahead in either availability clock.
        signals.add("linked")
        if baseline:
            signals.add("baseline_and_link")
        for old in baseline:
            if old["context"] != item["context"]:
                continue
            signals.add("same_context")
            if not fresh:
                continue
            signals.add("new_wording")
            signals.add("same_baseline_order" if old["order"] == item["order"] else "other_order")
            if any(by_clock[r["context"], r["at"]] != 1 for r in (old, item)):
                signals.add("ambiguous_time")
                continue
            if not any(flags[k] for k in (old["key"], item["key"], item["event"])):
                signals.add("reviewable")
    return signals, rows


def inspect(**case):
    """Return flags for one window without any names, identifiers or verbatim text."""
    return _inspect(**case)[0]


def summarize(cases):
    """Counts by window and by distinct person. Reject duplicate windows and mixed controls."""
    people = defaultdict(set)
    counts = Counter()
    windows, subjects, domains = set(), set(), set()
    owners = {}
    for case in cases:
        require(isinstance(case, dict) and set(case) == {
            "archive", "subject", "industry", "before", "packet", "checks"
        }, "Expected a pre-cutoff case without outcome fields")
        p = case["subject"]
        flags, visible = _inspect(**case)
        for item in visible:
            if item["order"] is not None:
                owner = (p, item["industry"])
                require(owners.setdefault(item["order"], owner) == owner,
                        "A visible order has multiple owners or industries")
        key = (p, case["industry"], au.precise_stamp(case["before"]))
        require(key not in windows, "Repeated study window")
        windows.add(key)
        subjects.add(p)
        domains.add(case["packet"]["synthetic"])
        require(len(domains) == 1, "Keep synthetic and real cohorts separate")
        counts.update(flags)
        for flag in flags:
            people[flag].add(p)
    require(windows, "No study windows")
    return dict(format=FORMAT, synthetic=domains.pop(), model_calls=0, classifies_change=False,
                people=len(subjects), windows=len(windows),
                criteria={k: dict(windows=counts[k], people=len(people[k])) for k in CATEGORIES})


def demo():
    """The sample event and the later continuation involve different contexts."""
    p = au.read_object(DEMO / "independent-demo.json")
    person = p["subject"]
    return summarize([dict(archive=au.load_archive(DEMO / "profiles", person)[0], subject=person,
                           before="2026-01-01T00:00:00+08:00", industry=p["industry"], packet=p, checks={})])


def load_batch(manifest, profiles):
    """Use only one explicit private file. No discovery of unrelated people or automatic joins."""
    require(manifest.is_file() and not manifest.is_symlink(), "Check the batch file")
    batch = au.read_object(manifest)
    require(isinstance(batch, dict) and set(batch) == {"format", "cases"} and batch["format"] == FORMAT
            and isinstance(batch["cases"], list), "Bad study manifest")
    for entry in batch["cases"]:
        require(isinstance(entry, dict) and set(entry) == {"subject", "industry", "before", "packet", "checks"},
                "Unexpected study fields")
        yield dict(entry, archive=au.load_archive(profiles, entry["subject"])[0])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--profiles-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.manifest is None and args.profiles_dir is None:
            result = demo()
        else:
            require(args.manifest is not None and args.profiles_dir is not None, "Supply both local paths")
            result = summarize(load_batch(args.manifest, args.profiles_dir))
        print(au.canonical(result))
    except (OSError, ValueError, TypeError, OverflowError, AttributeError, KeyError, RecursionError):
        parser.error("Invalid local coverage input. Check the source manifest, clocks and bindings.")


if __name__ == "__main__":
    main()
