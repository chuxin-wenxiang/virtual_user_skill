"""Exploratory analysis of already sealed three-condition studies, entirely offline.

All comparisons keep the original grades. This module does not write raw text,
resolve identities, call services or manufacture human evaluations.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from statistics import mean

import contrast_diagnostics as cd
from contrast_diagnostics import et, au, vw, require, digest
import question_formats as qf

VERSION = "contrast-evidence-use-v1"
# Literal cues only. False alarms and paraphrases are possible.
GRADE_WORDS = re.compile(r'promoter|passive|detractor|[0-9]+\s*分|类[别型]|推荐者|NPS', re.I)


def reason_format(key, raw, saved):
    """Look inside rejected Q3 outputs for grade language without scoring those outputs."""
    et.check_seal(key, raw, saved)
    out = Counter()
    replies = {r["slot"]: r["answer"] for r in raw["responses"]}
    for row in key["rows"]:
        if row["question"] != "Q3" or saved["states"][row["slot"]] != "invalid":
            continue
        answer = replies[row["slot"]]
        out["invalid"] += 1
        if not isinstance(answer, dict):
            continue
        if isinstance(answer.get("reason"), str) and answer["reason"].strip():
            out["nonempty_reason"] += 1
            out["grade_word_in_reason"] += bool(GRADE_WORDS.search(answer["reason"]))
    return dict(out)


def references(data):
    """Count usage in structurally accepted answers. A cited quote can still be unrelated."""
    totals = {q: {arm: Counter() for arm in et.ARMS} for q in et.QUESTIONS}
    for v in data.values():
        history = v["history"]
        tags = {t["ref"] for t in history["tag_times"]}
        scores = {t["ref"] for t in history["surveys"]}
        latest = history["surveys"][-1]
        dates = {t["ref"]: au.date_value(t["date"]) for t in history["feedback"]}
        for q, methods in totals.items():
            for arm, count in methods.items():
                complete = 0
                for i in cd.REPEATS:
                    answer = v["answers"][q, arm, i]
                    count["planned"] += 1
                    count[answer["state"]] += 1
                    if answer["state"] != "answered":
                        continue
                    complete += 1
                    used = set(answer["refs"])
                    require(used and used <= (tags if arm == "tags" else tags | scores | dates.keys()),
                            "A citation is outside the history")
                    quotes = used.intersection(dates) if arm == "text" else set()
                    late = any(dates[ref] >= au.date_value(latest["date"]) for ref in quotes)
                    last = latest["ref"] in used
                    count.update(has_tag=bool(tags & used), only_tags=used <= tags, only_scores=used <= scores,
                                 has_score=bool(scores & used), has_quote=bool(quotes), only_quotes=used <= quotes,
                                 has_latest=last, quote_since_latest=late, latest_and_recent=last and late)
                    if q == "Q2" and v["latest"] in et.CHOICES:
                        different = answer["direction"] != v["latest"]
                        count["agrees_with_latest"] += not different
                        count["different_without_both"] += different and not (late and last)
                        count["different_with_both"] += different and late and last
                count["people_any_answer"] += complete > 0
                count["people_three_answers"] += complete == et.REPS
    return totals


def paired_change(data):
    """Separate changes in coverage from switches between two substantive Q2 estimates."""
    result = {}
    for a, b in et.PAIRS:
        plan, overlap = Counter(), Counter()
        for v in data.values():
            for i in cd.REPEATS:
                left, right = [v["answers"]["Q2", arm, i] for arm in (a, b)]
                both = left["state"] == right["state"] == "answered"
                x, y = (item["direction"] == v["truth"] for item in (left, right))
                outcome = ("both_correct" if x and y else "gain" if x else "loss" if y else "both_miss")
                plan[outcome] += 1
                if both:
                    overlap[outcome] += 1
        require(sum(plan.values()) == len(data)*et.REPS, "Bad Q2 denominator")
        result[a+"-minus-"+b] = {"all": dict(plan), "both_answered": dict(overlap),
                                  "overlap_count": sum(overlap.values()),
                                  "difference": plan["gain"] - plan["loss"]}
    return result


def citation_streams(data):
    """Select only the exact historical texts referenced in accepted C responses."""
    streams = cd.source_texts(data)
    for p, v in data.items():
        quotes = {t["ref"]: cd.clean(t["text"]) for t in v["history"]["feedback"]}
        groups = []
        for i in cd.REPEATS:
            answer = v["answers"]["Q3", "text", i]
            require(answer["state"] == "answered" or not answer["refs"], "Unexpected non-answer references")
            groups.append([quotes[k] for k in answer["refs"] if k in quotes])
        streams[p]["streams"]["cited"] = groups
    return streams


def direct(vectors, pairs):
    """Use identical paired people, targets and positions for quotes and hypotheses.

    Positive means the source text more often favored its own future feedback
    than the written hypothesis did. Descriptive only, even within a shared row.
    """
    people = [x for pair in pairs for x in pair]
    require(all(len(pair) == 2 for pair in pairs) and len(set(people)) == len(people)
            and set(people) <= set(vectors), "Invalid pairing")
    require(all(len(v["streams"][key]) == et.REPS for v in vectors.values() for key in ("cited", "text")),
            "Missing repeat positions")
    counts = Counter()
    paired_differences = []
    observed_people, observed_pairs = 0, 0
    for a, b in pairs:
        pair_delta = []
        covered = False
        for x, y in ((a,b), (b,a)):
            any_comparison = False
            for i in range(et.REPS):
                counts["planned"] += 1
                def points(method):
                    base = vectors[x]["streams"][method][i]
                    own = cd.similarity(base, vectors[x]["target"])
                    other = cd.similarity(base, vectors[y]["target"])
                    return None if own is None or other is None else cd.choice(own-other)

                source, reason = points("cited"), points("text")
                if source is None or reason is None:
                    counts["unavailable"] += 1
                    counts["no_source_vector"] += source is None
                    counts["no_reason_vector"] += reason is None
                    pair_delta.append(0)
                    continue
                covered = any_comparison = True
                counts["observed"] += 1
                pair_delta.append(source-reason)
                for kind, score in (("cited",source), ("reason",reason)):
                    counts[kind + {0: "_lost", 0.5: "_tied", 1: "_won"}[score]] += 1
                key = ("ties_involved" if .5 in (source,reason) else
                       "both_win" if source and reason else "cited_only_win" if source else
                       "reason_only_win" if reason else "both_lose")
                counts[key] += 1
            observed_people += any_comparison
        observed_pairs += covered
        paired_differences.append(mean(pair_delta))
    require(counts["planned"] == counts["unavailable"] + counts["observed"] == len(people)*et.REPS,
            "Bad matched denominator")
    return {"pairs": len(pairs), "unpaired_people": len(vectors)-len(people),
            "observed_pairs": observed_pairs, "observed_people": observed_people, "positions": dict(counts),
            "matched_difference_pp_all_planned": round(100*mean(paired_differences), 4) if observed_pairs else None,
            "descriptive_ci95_pp": et.interval(paired_differences) if observed_pairs >= 2 else None}


def analyze(key, raw, saved, targets, prompts, seed, encode=None):
    data = cd.dataset(key, raw, saved, targets, prompts)
    result = {"version": VERSION, "posthoc": True, "synthetic": key["synthetic"],
              "people": len(data), "human_scores": False, "answers_changed": 0,
              "manifest_sha256": digest(key), "seal_sha256": digest(saved), "target_sha256": digest(targets),
              "formats": qf.format_audit(key, raw, saved), "invalid_reasons": reason_format(key, raw, saved),
              "references": references(data), "Q2": paired_change(data)}
    if encode is not None:
        vectors = cd.vectorize(citation_streams(data), encode)
        result["matched_Q3"] = {k: direct(vectors, cd.pairing(data, seed, same)[0])
                                for k, same in (("industry_class", True), ("industry", False))}
    return result


def run(args):
    require(args.model_phases_ended, "End all generation before diagnosis")
    folder = et.private(args.dir)
    files = (args.spec, args.responses, folder/"answers-seal.private.json")
    for path in files:
        et.checked_file(path)
    spec, raw, saved = map(au.read_object, files)
    key = et.verify(folder, spec, args.profiles_dir, False)
    require(digest(key) == args.manifest_sha256 and digest(saved) == args.seal_sha256, "Wrong manifest or seal")
    et.check_seal(key, raw, saved)
    prompts = et.read_prompts(folder, key)
    cd.verify_source_packet(folder, key, raw, saved, prompts)
    require(bool(args.encoder) == bool(args.encoder_sha256), "Supply the local encoder and digest together")
    fn, versions = cd.offline_encoder(args.encoder, args.encoder_sha256) if args.encoder else (None, None)
    targets = et.outcomes(key, spec, args.profiles_dir, raw, saved)
    result = analyze(key, raw, saved, targets, prompts, spec["seed"], fn)
    result.update(versions=versions, encoder_sha256=args.encoder_sha256,
                  software={f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                            for f in map(Path, (__file__, cd.__file__, qf.__file__))})
    vw.save(folder/"evidence-use.private.json", result)
    return {"people": result["people"], "answers_changed": 0, "human_scores": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for opt in ("dir", "spec", "profiles-dir", "responses"):
        parser.add_argument("--"+opt, type=Path, required=True)
    for opt in ("manifest-sha256", "seal-sha256"):
        parser.add_argument("--"+opt, required=True)
    parser.add_argument("--model-phases-ended", action="store_true", required=True)
    parser.add_argument("--encoder", type=Path)
    parser.add_argument("--encoder-sha256")
    try:
        print(json.dumps(run(parser.parse_args())))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError, RuntimeError):
        parser.error("Check the sealed files, archive and local dependencies")


if __name__ == "__main__":
    main()
