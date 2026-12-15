"""Read completed v2027 research runs locally. Never change a run or send a request."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills/authentic-user-v2027/scripts"))

import attitude_baseline as ab
import authentic_user as au
import claim_protocol as cp
import topic_backtest as tb
import validation_workflow as vw
from validation_workflow import digest, require

ARMS = ("individual_memory", "historical_tag_baseline")
PROTOCOLS = {"typed-source-v2": 2, "field-bound-v3": 3, "atomic-bound-v4": 4, "decision-bound-v5": 5}


def reasons(wire, version):
    """Preserve the order and wording of the original explanation candidates."""
    require(wire.get("protocol_version") == version, "Wrong original protocol")
    if version in (2, 3):
        items = wire["inferences"]
    elif version == 4:
        items = [x for x in wire["atoms"] if x["kind"] == "topic_hypothesis"]
    else:
        require(version == 5, "Unsupported explanation format")
        items = wire["hypotheses"]
    require(isinstance(items, list) and all(isinstance(x["text"], str) and x["text"].strip()
                                           for x in items), "Invalid reason text")
    return [x["text"] for x in items]


def _read(path):
    require(path.is_file() and not path.is_symlink(), "Missing or linked run artifact")
    return au.read_object(path)


def verified(directory, ids):
    """Reconcile stored inputs and original receipts without applying a newer answer validator."""
    _, run, calls, prompts = vw.load_run(directory / "run")
    _, judges = vw.load_judges(directory / "judge", run)
    audit = _read(directory / "execution-audit.json")
    protocol = run["model_config"]["transport"]["response_protocol"]
    require(protocol in PROTOCOLS and audit["local_integrity_passed"] is True
            and audit["run_sha256"] == run["run_sha256"] and audit["complete_grid"] == len(calls),
            "A complete locally audited run is required")
    folders = ("attempts", "provider-events", "incoming", "receipt-index")
    for name in folders:
        path = directory / name
        require(not path.is_symlink() and {p.stem for p in path.glob("*.json")} == set(calls),
                "Incomplete or extra receipt files")
    hashes, responses, passed = {}, {}, 0
    for cid, call in calls.items():
        paths = {name: directory / name / (cid + ".json") for name in folders}
        attempt, event, envelope, index = [_read(paths[name]) for name in folders]
        require(vw.validate_response(run, calls, prompts, envelope, check_answer=False) == cid,
                "Response belongs to a different call")
        require(envelope["origin"] == "provider_response" and index["call_id"] == attempt["call_id"] == cid
                and index["run_sha256"] == attempt["run_sha256"] == run["run_sha256"]
                and attempt["status"] in ("imported", "structural_failure"), "Incomplete attempt")
        receipt = event["response"]
        rid = receipt["id"]
        require(rid not in ids and rid == envelope["provider_request_id"] == index["provider_response_id"]
                and receipt["model"] == run["model_config"]["model"] and receipt["status"] == "completed",
                "Mismatched or reused receipt")
        ids.add(rid)
        passed += attempt["status"] == "imported"
        for name, field in (("provider-events", "receipt_sha256"), ("incoming", "envelope_sha256")):
            sha = hashlib.sha256(paths[name].read_bytes()).hexdigest()
            require(sha == index[field], "Saved response checksum mismatch")
            hashes[cid + "/" + name] = sha
        wire = envelope["answer"]["wire_answer"]
        require(au.canonical(json.loads(event["text"])) == au.canonical(wire), "Original output changed")
        if call["question_id"] == "Q3":
            responses[cid] = dict(reasons=reasons(wire, PROTOCOLS[protocol]),
                                  strict=attempt["status"] == "imported")
    require(digest(hashes) == audit["receipt_index_sha256"] and passed == audit["wire_contract_pass"],
            "Stored audit differs from run")
    return run, prompts, judges, responses, digest(hashes)


def check_conditions(memory, baseline, target, end):
    """The paired comparison must ask the same question with the same survey tags."""
    require(memory["question"] == baseline["question"], "Different questions across arms")
    rows = memory["user_context"]["evidence"]
    tags = baseline["user_context"]["evidence"]
    require(all(r["kind"] in ("survey", "verbatim") and r["industry"] == target["industry"]
                and au.date_value(r["date"]) < end for r in rows), "Cross-sector or post-cutoff record")
    require(all(set(r) == {"id","kind","industry","tag","count"} and r["industry"] == target["industry"]
                and r["kind"] == "historical_tag_summary" and type(r["count"]) is int and r["count"] > 0
                for r in tags), "Unexpected field or invalid tag baseline")
    actual = Counter(tag for r in rows if r["kind"] == "survey" for tag in r["tags"])
    proposed = {r["tag"]:r["count"] for r in tags}
    require(len(tags) == len(proposed) and actual == proposed, "Mismatched survey-tag counts")
    return rows


def assemble(directories):
    """Use a common evaluation population. Single-memory experiments have no comparator."""
    subjects, receipts, models, records = set(), set(), set(), []
    snapshots = []
    for directory in directories:
        run, prompts, judges, results, checksum = verified(Path(directory), receipts)
        models.add(run["model_config"]["model"])
        snapshots.append([run["run_sha256"], checksum, digest(judges), digest(results)])
        require(len(results) == len(judges) * 4, "Expected two arms and two answers per person")
        for case, judge in sorted(judges.items()):
            identity = judge["buyer_id"]
            require(isinstance(identity, str) and identity and identity not in subjects,
                    "Missing or repeated subject across runs")
            subjects.add(identity)
            target = judge["holdout"]
            end = au.date_value(judge["cutoff_exclusive"])
            require(target["kind"] == "verbatim" and target["industry"] in au.INDUSTRIES
                    and au.date_value(target["date"]) == end and isinstance(target["text"], str)
                    and type(target["score"]) is int and 0 <= target["score"] <= 10
                    and judge["hidden_segment"] == ab.segment(target["score"]), "Invalid reference target")
            data = {"token": digest(["topic-choice-1", identity]), "industry": target["industry"],
                    "category": judge["hidden_segment"], "target": tb.clean(target["text"]).strip(),
                    "usable": cp.meaningful(target["text"]), "arms": {}}
            require(set(judge["condition_map"].values()) == set(ARMS), "A paired run is required")
            by_arm = {}
            for arm, name in judge["condition_map"].items():
                inputs = prompts[f"{case}/{arm}/Q3.txt"]["payload"]
                require(inputs["question_id"] == "Q3", "Wrong question")
                by_arm[name] = inputs
                data["arms"][name] = [results[f"{case}-{arm}-Q3-r{rep}"] for rep in (1, 2)]
            rows = check_conditions(by_arm[ARMS[0]],by_arm[ARMS[1]],target,end)
            data["quotes"] = [tb.clean(r["text"]).strip() for r in rows if r["kind"] == "verbatim"
                              and cp.meaningful(r["text"])]
            data["tags"] = [t for r in rows if r["kind"] == "survey" for t in r["tags"]]
            records.append(data)
    require(records and len(models) == 1, "Use paired runs from one generator alias")
    return records, digest(sorted(snapshots))


def pair(rows, rng=None):
    blocks = defaultdict(list)
    require(len({r["token"] for r in rows}) == len(rows), "Repeated subject token")
    for row in rows:
        if row["usable"]:
            blocks[(row["industry"], row["category"])].append(row)
    pairs, odd = [], 0
    for name, block in sorted(blocks.items()):
        block.sort(key=lambda r: r["token"])
        if rng is not None:
            rng.shuffle(block)
        pairs.extend(zip(block[::2], block[1::2]))
        odd += len(block) % 2
    counts = {"people": len(rows), "no_target_text": sum(not r["usable"] for r in rows),
              "unpaired": odd, "pairs": len(pairs)}
    require(2 * len(pairs) + odd + counts["no_target_text"] == len(rows), "Incomplete denominator")
    return pairs, counts


def normalized(value):
    return "".join(value.split())


def duplicate_history(row):
    return any(normalized(x) == normalized(row["target"]) for x in row["quotes"])


def same_target(a, b):
    return normalized(a["target"]) == normalized(b["target"])


def repeated_choices(blocks):
    """Each matched pair has two subjects, each with two own/other/undecided outcomes."""
    require(blocks, "A matched pair is required")
    counts = Counter(dict.fromkeys(("both_own","both_other","changed","unresolved"),0))
    own_per_pair = []
    same_target_pairs = 0
    for block in blocks:
        require(len(block)==2, "A pair needs two people")
        categories = []
        for repeats in block:
            require(len(repeats)==2 and all(v in ("own","other","unresolved") for v in repeats),
                    "Two repeat outcomes are required")
            a,b = repeats
            category = ("unresolved" if "unresolved" in repeats else "changed" if a!=b
                        else "both_own" if a=="own" else "both_other")
            categories.append(category)
            counts[category] += 1
        own_per_pair.append(categories.count("both_own")/2)
        # One person's own feedback is the other person's foil.
        same_target_pairs += set(categories)=={"both_own","both_other"}
    people = 2*len(blocks)
    return {"people":people, "counts":dict(counts), "both_own_fraction":counts["both_own"]/people,
            "same_explicit_choice_fraction":(counts["both_own"]+counts["both_other"])/people,
            "pairs_all_four_own":own_per_pair.count(1.0),
            "pairs_all_four_same_target":same_target_pairs}, own_per_pair


def paired_repeats(memory, labels):
    """Keep missing, invalid or tied answers in the same per-person denominator."""
    require(len(memory)==len(labels), "Unequal numbers of pairs")
    first, x = repeated_choices(memory)
    second, y = repeated_choices(labels)
    delta = [a-b for a,b in zip(x,y,strict=True)]
    return {"pairs":len(delta),"memory":first,"labels":second,
            "both_own_difference":sum(delta)/len(delta),
            "pair_wins_ties_losses":[sum(d>0 for d in delta),delta.count(0),sum(d<0 for d in delta)]},delta
