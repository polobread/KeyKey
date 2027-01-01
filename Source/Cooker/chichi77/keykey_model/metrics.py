"""Regression summaries migrated from the MIT batch evaluator."""
from collections import Counter,defaultdict
from pathlib import Path
import csv
from .readings import han,query_for_reading
ROOT=Path(__file__).resolve().parents[4]/'DataSource/AISyntheticBigram'
COMMON_CHARACTER_WORDS=ROOT/'common-single-character-words.tsv'
RANKED_CHARACTER_WORDS=ROOT/'common-single-character-pronunciations-1500.tsv'
def comparison(before, after):
    if len(before) != len(after) or not before:
        raise ValueError("Both versions must cover the same nonempty sample")
    deltas = [b["total_actions"] - a["total_actions"] for a, b in zip(before, after)]
    old, new = sum(r["total_actions"] for r in before), sum(r["total_actions"] for r in after)
    def all_character_corrections(report):
        if "character_correction_summary" in report:
            return sum(row["changes"] for row in report["character_correction_summary"])
        return sum(len(row["changes"]) * row["events"] for row in report.get("correction_summary", []))
    old_character_corrections = sum(all_character_corrections(report) for report in before)
    new_character_corrections = sum(all_character_corrections(report) for report in after)
    return {"before": old, "after": new, "delta": new - old, "reduction_percent": 100 * (old - new) / old,
            "improved_articles": sum(d < 0 for d in deltas), "unchanged_articles": sum(d == 0 for d in deltas),
            "regressed_articles": sum(d > 0 for d in deltas), "worst_regression": max(0, max(deltas)),
            "saved_actions": sum(-d for d in deltas if d < 0), "added_actions": sum(d for d in deltas if d > 0),
            "passes": new < old and all(d <= 0 for d in deltas),
            "syllables": sum(r["syllables"] for r in before),
            "corrections_before": sum(r["corrections"] for r in before),
            "corrections_after": sum(r["corrections"] for r in after),
            "character_corrections_before": old_character_corrections,
            "character_corrections_after": new_character_corrections}

def aggregate_character_corrections(reports):
    """Combine per-article character substitutions without attributing action cost twice."""
    grouped = {}
    for article_index, report in enumerate(reports):
        for row in report.get("character_correction_summary", []):
            character = row["character"]
            combined = grouped.setdefault(character, {
                "character": character, "changes": 0, "events": 0, "articles": set(), "sources": {},
            })
            combined["changes"] += row["changes"]
            combined["events"] += row["events"]
            combined["articles"].add(article_index)
            for source in row["sources"]:
                combined["sources"][source["from"]] = combined["sources"].get(source["from"], 0) + source["changes"]
    result = []
    for row in grouped.values():
        result.append({
            **{key: value for key, value in row.items() if key not in ("articles", "sources")},
            "articles": len(row["articles"]),
            "sources": [{"from": source, "changes": changes}
                        for source, changes in sorted(row["sources"].items(), key=lambda item: (-item[1], item[0]))],
        })
    return sorted(result, key=lambda row: (-row["changes"], row["character"]))

def load_common_character_words(path=COMMON_CHARACTER_WORDS):
    words = []
    seen = set()
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 3 or len(fields[0]) != 1 or fields[0] in seen:
            raise ValueError(f"{path}:{number}: invalid common single-character word")
        seen.add(fields[0])
        words.append({"character": fields[0], "reading": fields[1], "group": fields[2]})
    if not words:
        raise ValueError(f"{path}: common character list is empty")
    return words

def load_common_characters(path=COMMON_CHARACTER_WORDS):
    return frozenset(row["character"] for row in load_common_character_words(path))

def common_correction_totals(reports, characters):
    """Count corrected basic characters and involved paid selections."""
    corrected = selection_events = selection_actions = 0
    for report in reports:
        if "character_correction_summary" in report:
            corrected += sum(row["changes"] for row in report["character_correction_summary"]
                             if row["character"] in characters)
        if "correction_summary" in report:
            for row in report["correction_summary"]:
                selected_changes = [change for change in row["changes"] if change["to"] in characters]
                corrected += (0 if "character_correction_summary" in report else
                              len(selected_changes) * row["events"])
                if selected_changes:
                    selection_events += row["events"]
                    selection_actions += row.get("actions", 0)
        elif "character_correction_summary" in report:
            # Older/custom reports without the event summary can overcount one
            # phrase selection across multiple target characters. Current reports
            # always take the exact event-level branch above.
            selection_events += sum(row["events"] for row in report["character_correction_summary"]
                                    if row["character"] in characters)
    return {"corrected_characters": corrected, "selection_events": selection_events,
            "selection_actions": selection_actions}

def common_corrections_by_character(reports, characters):
    counts = Counter({character: 0 for character in sorted(characters)})
    for report in reports:
        if "character_correction_summary" in report:
            for row in report["character_correction_summary"]:
                if row["character"] in characters:
                    counts[row["character"]] += row["changes"]
        else:
            for row in report.get("correction_summary", []):
                for change in row["changes"]:
                    if change["to"] in characters:
                        counts[change["to"]] += row["events"]
    return dict(counts)

def load_ranked_character_words(path=RANKED_CHARACTER_WORDS):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    expected_fields = ["排名", "單字", "習慣讀音", "字典音", "破音字音", "全部收錄音", "判定依據", "資料來源"]
    if not rows or list(rows[0]) != expected_fields:
        raise ValueError(f"{path}: unexpected pronunciation TSV columns")
    characters = [row["單字"] for row in rows]
    if (len(rows) != 1500 or [int(row["排名"]) for row in rows] != list(range(1, 1501))
            or len(set(characters)) != len(characters)
            or any(len(character) != 1 or not han(character) for character in characters)):
        raise ValueError(f"{path}: expected ranks 1..1500 and unique single Han characters")
    bands = ((100, "0001–0100"), (300, "0101–0300"), (600, "0301–0600"),
             (1000, "0601–1000"), (1500, "1001–1500"))
    result = []
    for rank, row in enumerate(rows, 1):
        character = row["單字"]
        habitual = row["習慣讀音"].strip()
        habitual = habitual[1:] + "˙" if habitual.startswith("˙") else habitual
        query_for_reading(habitual)
        group = next(label for limit, label in bands if rank <= limit)
        result.append({
            "character": character, "reading": habitual, "group": group, "rank": rank,
            "dictionary_reading": row["字典音"], "alternate_readings": row["破音字音"],
            "all_recorded_readings": row["全部收錄音"], "rationale": row["判定依據"],
            "claimed_source": row["資料來源"],
        })
    return result
