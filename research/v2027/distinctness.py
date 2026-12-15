"""Local matched-choice baselines. No simulation, model service or reviewer labels."""
import argparse
from functools import lru_cache
from pathlib import Path
import random
from statistics import mean

import comparison as data
import pair_backtest as pb
from validation_workflow import require, save, digest
import authentic_user as au

SEED = 20261215
EPS = 0.000001


def preference(left, right):
    if abs(left - right) <= EPS:
        return 0.5
    return float(left > right)


def intervals(values):
    """Pair-level sampling. Sign flips describe symmetry under an exchangeability assumption."""
    import numpy as np
    n = len(values)
    require(n, "At least one matched pair is required")
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(SEED)
    samples = arr[rng.integers(0, n, size=(5000, n))].mean(axis=1)
    observed = abs(arr.mean())
    if n <= 18:
        flips = np.arange(1 << n)
        simulated = np.zeros(len(flips))
        for i, v in enumerate(values):
            simulated += v * (2 * ((flips >> i) & 1) - 1)
        prob = (abs(simulated / n) >= observed - 1e-12).mean()
        kind = "exact"
    else:
        rng = np.random.default_rng(SEED)
        trials = rng.choice([-1, 1], size=(5000, n)) @ arr / n
        prob = (1 + int((abs(trials) >= observed - 1e-12).sum())) / 5001
        kind = "monte_carlo"
    return {"ci95": np.percentile(samples, [2.5, 97.5]).tolist(),
            "sign_flip_two_sided": float(prob), "sign_flip_method": kind}


def summary(left, right):
    """Each item is the average of both repeats and both people for one pair."""
    require(left and len(left) == len(right), "Unmatched score vectors")
    delta = [x - y for x, y in zip(left, right)]
    return {"pairs": len(left), "memory": mean(left), "labels": mean(right),
            "difference": mean(delta), "pair_wins": sum(v > 0 for v in delta),
            "pair_losses": sum(v < 0 for v in delta), "pair_ties": delta.count(0),
            **intervals(delta)}


def grams(text):
    s = data.normalized(text)
    return {s[i:i+3] for i in range(len(s)-2)}


def similarity(a,b):
    return len(a & b) / len(a | b) if a | b else 0.0


def score(rows, vectors):
    import numpy as np
    lookup = {r["token"]: r for r in rows}
    pairs, counts = data.pair(rows)
    require(pairs, "No comparable users")
    dimension = len(next(iter(vectors.values())))
    zero = np.zeros(dimension)

    @lru_cache(maxsize=None)
    def point(token, other, arm, repeat, method):
        person = lookup[token]
        output = person["arms"][arm][repeat]
        texts = output["reasons"]
        if method == "strict" and not output["strict"]:
            texts = []
        if method in ("quotes", "tags"):
            texts = person[method]
        elif method != "all":
            texts = texts[:1]
        if not texts:
            return 0.5, False
        if data.same_target(person, lookup[other]):
            return 0.5, True
        targets = (person["target"], lookup[other]["target"])
        if method == "lexical":
            values = [similarity(grams(texts[0]), grams(t)) for t in targets]
        else:
            center = pb.normalize(sum((vectors[x] for x in texts), zero))
            values = [float(center @ vectors[t]) for t in targets]
        return preference(*values), True

    def grid(blocks, arm, method="first"):
        return [[point(a["token"], b["token"], arm, rep, method)
                 for a, b in (pair, pair[::-1]) for rep in range(2)] for pair in blocks]

    def paired(blocks, method, versus=None):
        raw = [grid(blocks, data.ARMS[0], method), grid(blocks, data.ARMS[1], versus or method)]
        values = [[mean(x for x, _ in row) for row in v] for v in raw]
        s = summary(*values)
        s["positions_per_arm"] = 4 * len(blocks)
        for name, v in zip(("memory", "labels"), raw):
            all_scores = [x for row in v for x in row]
            s[name+"_covered"] = sum(ok for x, ok in all_scores)
            s[name+"_zero_if_missing"] = mean(x if ok else 0.0 for x,ok in all_scores)
        return s
    panels = {k: paired(pairs,k) for k in ("first", "strict", "all", "lexical")}
    panels["history_only"] = paired(pairs, "quotes", "tags")
    unique = [p for p in pairs if not any(data.duplicate_history(r) for r in p)]
    panels["no_repeated_target"] = paired(unique, "first") if unique else None
    # Post hoc. Suppress both arms in a slot when either explicitly says "标签".
    # Never edit the wording. Equal weight per retained subject and per complete pair.
    kept = [[], []]
    slots = 0
    for group in pairs:
        row_scores = [[], []]
        n = 0
        for a, b in (group,group[::-1]):
            reps = [r for r in range(2) if not any("标签" in (a["arms"][arm][r]["reasons"] or [""])[0]
                                                   for arm in data.ARMS)]
            if not reps:
                break
            n += len(reps)
            for side, arm in enumerate(data.ARMS):
                row_scores[side].append(mean(point(a["token"],b["token"],arm,r,"first")[0] for r in reps))
        else:
            slots += n
            for side in range(2):
                kept[side].append(mean(row_scores[side]))
    panels["posthoc_no_label_word"] = (dict(summary(*kept), positions_per_arm=slots) if slots else None)
    rng = random.Random(SEED)
    shifts = []
    for _ in range(1000):
        rematched, _ = data.pair(rows, rng)
        scores = [mean(x for p in grid(rematched,arm) for x,ok in p) for arm in data.ARMS]
        shifts.append(scores[0] - scores[1])
    return {"counts": counts, "panels": panels, "identical_targets": sum(data.same_target(*p) for p in pairs),
            "rematched_mean_delta": mean(shifts), "rematched_range": np.percentile(shifts,[2.5,97.5]).tolist(),
            "scope":"Post hoc paired similarity, no independent human ratings or simulation accuracy."}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cohort", action="append", required=True, type=Path)
    cli.add_argument("--model-dir", type=Path, required=True)
    cli.add_argument("--model-seal", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    require(not any(args.output.resolve().is_relative_to(c.resolve()) for c in args.cohort),
            "Keep reports outside the original cohorts")
    rows, checksum = data.assemble(args.cohort)
    model = pb.model_digest(args.model_dir)
    require(model == au.read_object(args.model_seal)["model"], "Encoder checkpoint changed")
    texts = set()
    for row in rows:
        texts.update([row["target"], *row["quotes"], *row["tags"]])
        for answers in row["arms"].values():
            for record in answers:
                texts.update(record["reasons"])
    encode, versions = pb.encoder(args.model_dir)
    result = score(rows,encode(sorted(texts - {""})))
    result.update(source_sha256=checksum, model_sha256=digest(model), versions=versions)
    save(args.output,result)
    print(au.canonical(result["counts"]))


if __name__ == "__main__":
    main()
