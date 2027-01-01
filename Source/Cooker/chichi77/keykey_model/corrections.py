"""Reviewed, phase-specific corrections with exact key and coverage checks."""
import csv
import math
from collections import Counter
from .database import connect

PHASES = ("pre-training", "post-training", "post-generation", "post-pruning")
ACTIONS = {
    "add-unigram": ("unigrams", ["qstring", "current"]),
    "set-unigram": ("unigrams", ["qstring", "current"]),
    "remove-unigram": ("unigrams", ["qstring", "current"]),
    "add-bigram": ("bigrams", ["qstring", "previous", "current"]),
    "set-bigram": ("bigrams", ["qstring", "previous", "current"]),
    "remove-bigram": ("bigrams", ["qstring", "previous", "current"]),
}
REQUIRED = {"id", "action", "phase", "qstring", "previous", "current", "probability", "reason"}


def load_rules(path):
    if not path:
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        fields = reader.fieldnames or []
        if not REQUIRED <= set(fields) or len(fields) != len(set(fields)):
            raise ValueError("Missing/duplicate correction columns: " + str(path))
        rows = list(reader)
    identifiers, keys = set(), set()
    for row in rows:
        if None in row or any(row.get(key) is None for key in REQUIRED):
            raise ValueError("Incomplete correction row: " + str(path))
        identifier = row["id"]
        if not identifier or not row["reason"].strip():
            raise ValueError("Correction requires id and reason")
        if identifier in identifiers:
            raise ValueError("Duplicate correction ID: " + identifier)
        identifiers.add(identifier)
        if row["phase"] not in PHASES:
            raise ValueError("Unknown correction phase: " + row["phase"] + " / " + identifier)
        if row["action"] not in ACTIONS:
            raise ValueError("Unknown correction action: " + row["action"] + " / " + identifier)
        table, columns = ACTIONS[row["action"]]
        key = (row["phase"], table, *(row[column] for column in columns))
        if key in keys:
            raise ValueError("Conflicting corrections in same phase: " + identifier)
        keys.add(key)
        parts = row["qstring"].split(" ")
        if not all(parts) or len(parts) != (2 if table == "bigrams" else 1):
            raise ValueError("Invalid correction reading boundary: " + identifier)
        for field in ("probability", "expected_probability", "backoff"):
            if (field == "probability" and not row["action"].startswith("remove-")) or row.get(field):
                if not math.isfinite(float(row.get(field, ""))):
                    raise ValueError("Nonfinite correction " + field + ": " + identifier)
    return rows


def check_coverage(rows, plan):
    available = set()
    for item, _ in plan:
        kind = item["type"]
        if kind == "lexicon":
            available.add("pre-training")
        elif kind == "corrections":
            phase = item.get("options", {}).get("phase", "post-training")
            if phase != "post-training":
                raise ValueError("The corrections stage must use post-training; other phases have dedicated stages")
            available.add(phase)
        elif kind == "generation":
            available.add("post-generation")
        elif kind == "pruning":
            available.add("post-pruning")
    unused = [row["id"] for row in rows if row["phase"] not in available]
    if unused:
        raise ValueError("Corrections have no planned application stage: " + ", ".join(unused))
    return {"rows": len(rows), "by_phase": dict(Counter(r["phase"] for r in rows)),
            "by_action": dict(Counter(r["action"] for r in rows))}


def verify_applied(env):
    rows = getattr(env, "correction_rules", None)
    if rows is None:
        rows = load_rules(env.rule_paths.get("corrections"))
    expected = {row["id"] for row in rows}
    applied = getattr(env, "applied_corrections", set())
    if applied != expected:
        raise ValueError("Unapplied/unexpected corrections: missing=" + repr(sorted(expected - applied))
                         + " unexpected=" + repr(sorted(applied - expected)))
    result = {"expected": len(expected), "applied": len(applied), "all_applied": True,
              "ids": sorted(applied)}
    env.write_json("correction-coverage.json", result)
    return result


def apply(env, phase):
    if phase not in PHASES:
        raise ValueError("Unknown correction phase: " + phase)
    rows = getattr(env, "correction_rules", None)
    if rows is None:
        rows = load_rules(env.rule_paths.get("corrections"))
    rows = [row for row in rows if row["phase"] == phase]
    if not rows:
        return {"phase": phase, "applied": 0}
    applied = getattr(env, "applied_corrections", set())
    if any(row["id"] in applied for row in rows):
        raise ValueError("Correction cannot be applied more than once")
    target = env.stage_file("corrections-" + phase + ".db")
    env.copy_current(target)
    audit = []
    with connect(target, env.log, write=True) as db:
        for row in rows:
            action = row["action"]
            table, columns = ACTIONS[action]
            key = tuple(row[column] for column in columns)
            where = " AND ".join(column + "=?" for column in columns)
            old = db.execute("SELECT probability FROM " + table + " WHERE " + where, key).fetchall()
            add = action.startswith("add-")
            if (add and old) or (not add and len(old) != 1):
                raise ValueError("Correction must match exactly one existing entry or absent new key: " + row["id"])
            if row.get("expected_probability") and (
                not old or float(row["expected_probability"]) != old[0][0]
            ):
                raise ValueError("Stale correction precondition: " + row["id"])
            if action.startswith("remove-"):
                db.execute("DELETE FROM " + table + " WHERE " + where, key)
            else:
                score = float(row["probability"])
                if add:
                    fields, values = columns + ["probability"], (*key, score)
                    if table == "unigrams":
                        fields += ["backoff"]
                        values += (float(row.get("backoff") or 0),)
                    db.execute("INSERT INTO " + table + "(" + ",".join(fields) + ") VALUES("
                               + ",".join("?" for _ in values) + ")", values)
                else:
                    db.execute("UPDATE " + table + " SET probability=? WHERE " + where, (score, *key))
            after = db.execute("SELECT probability FROM " + table + " WHERE " + where, key).fetchall()
            audit.append({"id": row["id"], "action": action, "key": key, "before": old,
                          "after": after, "reason": row["reason"]})
    env.current = target
    env.applied_corrections = applied | {row["id"] for row in rows}
    env.write_json("corrections-" + phase + ".json", audit)
    return {"phase": phase, "applied": len(audit)}
