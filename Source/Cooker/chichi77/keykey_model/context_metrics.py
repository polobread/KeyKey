"""Metrics/calibration independent of torch and all core behavior (MIT)."""
from collections import Counter
import math


def decision(probability, group, threshold):
    ranked = sorted(range(len(probability)), key=lambda i: probability[i], reverse=True)
    top = ranked[0]
    confidence = probability[top]
    margin = confidence - probability[ranked[1]]
    return group["characters"][top] if confidence >= threshold["confidence"] and margin >= threshold["margin"] else None


def classify(rows, probabilities, groups):
    n = len(rows)
    correct = 0
    confusion = Counter()
    by = {}
    characters = {}
    for row, prob in zip(rows, probabilities):
        group = groups[row["group"]]
        guess = group["characters"][max(range(len(prob)), key=prob.__getitem__)]
        good = guess == row["label"]
        correct += good
        confusion[row["label"] + "→" + guess] += 1
        item = by.setdefault(group["id"], {"total": 0, "correct": 0})
        item["total"] += 1
        item["correct"] += good
        char = characters.setdefault(row["label"], {"total": 0, "correct": 0})
        char["total"] += 1
        char["correct"] += good
    for item in list(by.values()) + list(characters.values()):
        item["accuracy"] = item["correct"]/item["total"]
    return {"total": n, "correct": correct, "accuracy": correct/n if n else None,
            "by_group": by, "per_character": characters, "macro_character_recall": sum(c["accuracy"] for c in characters.values())/len(characters) if characters else None, "confusion": dict(confusion)}


def simulated(rows, probabilities, groups, thresholds):
    """Initial-correct and uniform-wrong scenarios; not measured engine error rate."""
    totals = Counter(total=len(rows))
    for row, prob in zip(rows, probabilities):
        group = groups[row["group"]]
        prediction = decision(prob, group, thresholds[group["id"]])
        if prediction is None:
            continue
        totals["proposals"] += 1
        totals["false_changes_if_initially_correct"] += prediction != row["label"]
        totals["repairs_if_initially_wrong"] += prediction == row["label"]
    n = len(rows)
    return {**dict(totals),
            "conditional_false_change_rate": totals["false_changes_if_initially_correct"]/n if n else None,
            "repair_rate_if_wrong": totals["repairs_if_initially_wrong"]/n if n else None}


def calibrate(rows, probabilities, groups, config):
    thresholds = {}
    report = {}
    prior = config["assumed_initial_error_rate"]
    for i, group in enumerate(groups):
        subset = [(r, p) for r, p in zip(rows, probabilities) if r["group"] == i and r["novel"]]
        rs = [r for r, p in subset]
        ps = [p for r, p in subset]
        best = None
        trials = []
        for confidence in config["confidence_grid"] + [1.01]:
            for margin in config["margin_grid"]:
                threshold = {"confidence": confidence, "margin": margin}
                metrics = simulated(rs, ps, groups, {group["id"]: threshold})
                harm = metrics.get("false_changes_if_initially_correct", 0)
                repair = metrics.get("repairs_if_initially_wrong", 0)
                net = prior*repair-(1-prior)*harm
                # Low evidence fails closed. A no-op is always available.
                per_character = {}
                for char in group["characters"]:
                    positions = [j for j,r in enumerate(rs) if r["label"] == char]
                    failures = sum(decision(ps[j], group, threshold) not in (None, char) for j in positions)
                    per_character[char] = {"examples": len(positions), "false_changes": failures,
                                           "rate": failures/len(positions) if positions else None}
                allowed = (len(rs) >= config["minimum_dev_examples"]
                           and metrics["conditional_false_change_rate"] <= config["maximum_conditional_false_change_rate"]
                           and all(v["examples"] >= config.get("minimum_dev_per_character", 0)
                                   and (v["rate"] or 0) <= config["maximum_conditional_false_change_rate"]
                                   for v in per_character.values()))
                trials.append({"threshold": threshold, **metrics, "assumed_net": net, "allowed": allowed, "per_character": per_character})
                if allowed and (best is None or (net, confidence, margin) > best[0]):
                    best = ((net, confidence, margin), threshold)
        thresholds[group["id"]] = best[1] if best else {"confidence": 1.01, "margin": 1.0}
        report[group["id"]] = {"novel_dev_examples": len(rs), "selected": thresholds[group["id"]], "trials": trials}
    return thresholds, {"role": "dev-only calibration; assumed error prior is not an observed engine rate",
                        "config": config, "families": report}


def shadow_metrics(rows, probabilities, groups, thresholds):
    totals = Counter(total=len(rows), baseline_correct=0, after_correct=0, repair=0, harm=0, wrong_change=0, keep=0, changed=0)
    by = {}
    events = []
    for row, prob in zip(rows, probabilities):
        group = groups[row["group"]]
        proposal = decision(prob, group, thresholds[group["id"]])
        output = proposal or row["baseline"]
        before = row["baseline"] == row["label"]
        after = output == row["label"]
        event = "repair" if not before and after else "harm" if before and not after else "wrong_change" if output != row["baseline"] else "keep"
        totals["baseline_correct"] += before
        totals["after_correct"] += after
        totals[event] += 1
        totals["changed"] += output != row["baseline"]
        item = by.setdefault(group["id"], Counter(total=0))
        item["total"] += 1
        item["baseline_wrong"] += not before
        item[event] += 1
        if output != row["baseline"]:
            events.append({**row, "prediction": output, "event": event, "probabilities": prob})
    transitions=Counter((r["baseline"],r["prediction"],r["label"],r["event"]) for r in events)
    denominator = totals["baseline_correct"]
    return {**dict(totals), "transitions":[{"baseline":a,"proposal":b,"truth":c,"event":e,"count":n}
              for (a,b,c,e),n in sorted(transitions.items())], "net_correct_characters": totals["after_correct"]-totals["baseline_correct"],
            "false_change_rate_among_initially_correct": totals["harm"]/denominator if denominator else None,
            "wrong_change_rate_among_changes": (totals["harm"]+totals["wrong_change"])/totals["changed"] if totals["changed"] else None,
            "by_group": {k: dict(v) for k,v in by.items()}, "changes": events,
            "interpretation": "independent shadow character decisions, not closed-loop action savings"}


def wilson_upper(failures, total, z=1.96):
    if not total:
        return None
    p = failures/total
    return (p+z*z/(2*total)+z*math.sqrt(p*(1-p)/total+z*z/(4*total*total)))/(1+z*z/total)


def calibrate_snapshots(rows, probabilities, groups, config):
    """Native dev decisions only; gold membership never filters wrong-to-wrong cases."""
    if any(r.get("split") != "dev" for r in rows):
        raise ValueError("Native calibration requires development rows only")
    if any(r.get("view","noisy")!="noisy" for r in rows):
        raise ValueError("Reading controls cannot contribute to native safety support")
    thresholds,report = {},{}
    for i,group in enumerate(groups):
        pairs = [(r,p) for r,p in zip(rows,probabilities) if r["group"]==i and r["novel"]]
        rs,ps = [r for r,p in pairs],[p for r,p in pairs]
        best = None
        trials = []
        for confidence in config["confidence_grid"]+[1.01]:
            for margin in config["margin_grid"]:
                threshold = {"confidence":confidence,"margin":margin}
                metrics = shadow_metrics(rs,ps,groups,{group["id"]:threshold})
                per_character = {}
                for char in group["characters"]:
                    correct = [(r,p) for r,p in pairs if r["label"]==r["baseline"]==char]
                    harm = sum(decision(p,group,threshold) not in (None,char) for r,p in correct)
                    per_character[char] = {"initially_correct":len(correct),"harm":harm,
                                           "rate":harm/len(correct) if correct else None}
                budget = config.get("baseline_dev_harm_budget", {}).get(group["id"], {})
                allowed = (all(v["harm"] <= budget.get(c, float("inf")) for c,v in per_character.items()) and
                           len(rs)>=config["minimum_dev_examples"] and
                           all(v["initially_correct"]>=config["minimum_dev_per_character"] and
                               v["rate"]<=config["maximum_conditional_false_change_rate"] for v in per_character.values()))
                per_input_view={}
                for input_view in sorted({r.get("input_view","source") for r in rs}):
                    counts={}
                    for char in group["characters"]:
                        correct=[(r,p) for r,p in pairs if r.get("input_view","source")==input_view and r["label"]==r["baseline"]==char]
                        harm=sum(decision(p,group,threshold) not in (None,char) for r,p in correct)
                        counts[char]={"initially_correct":len(correct),"harm":harm,"rate":harm/len(correct) if correct else None}
                    per_input_view[input_view]=counts
                # A large synthetic stratum must not dilute real-source harm.
                view_safe=all(v["harm"]<=budget.get(c,float("inf")) and
                              (v["rate"] is None or v["rate"]<=config["maximum_conditional_false_change_rate"])
                              for counts in per_input_view.values() for c,v in counts.items())
                allowed=allowed and view_safe
                net = (metrics["repair"]-config.get("harm_cost",5)*metrics["harm"]
                       -config.get("wrong_change_cost",1)*metrics["wrong_change"])
                failures=[]
                if not view_safe:failures.append({"kind":"input_view_risk_limit","per_input_view":per_input_view})
                if len(rs)<config["minimum_dev_examples"]:
                    failures.append({"kind":"insufficient_group_support","observed":len(rs),"minimum":config["minimum_dev_examples"]})
                for c,v in per_character.items():
                    if v["initially_correct"]<config["minimum_dev_per_character"]:
                        failures.append({"kind":"insufficient_correct_novel_native_support","character":c,
                                         "observed":v["initially_correct"],"minimum":config["minimum_dev_per_character"]})
                    if v["rate"] is not None and v["rate"]>config["maximum_conditional_false_change_rate"]:
                        failures.append({"kind":"conditional_false_change_rate","character":c,"rate":v["rate"]})
                    if v["harm"]>budget.get(c,float("inf")):
                        failures.append({"kind":"baseline_harm_budget","character":c,"observed":v["harm"],"maximum":budget[c]})
                trials.append({"threshold":threshold,"repair":metrics["repair"],"harm":metrics["harm"],
                               "wrong_change":metrics["wrong_change"],"net_utility":net,"allowed":allowed,
                               "per_character":per_character,"per_input_view":per_input_view,"failure_reasons":failures,
                               "transitions":metrics["transitions"]})
                rank = (net,-metrics["harm"],confidence,margin)
                if allowed and (best is None or rank>best[0]):
                    best = rank,threshold
        thresholds[group["id"]] = best[1] if best else {"confidence":1.01,"margin":1.0}
        report[group["id"]] = {"novel_native_dev":len(rs),"selected":thresholds[group["id"]],"trials":trials}
    return thresholds,{"role":"independent native development snapshots only; no test or 131 fitting",
                        "config":config,"families":report}
