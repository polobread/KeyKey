"""Native Rust replay and action policy, migrated from the MIT evaluator."""
from __future__ import annotations
from dataclasses import dataclass,asdict
from pathlib import Path
from collections import Counter
import json,subprocess,os
from .readings import key_count,reading
def engine_path():
    p=Path(os.environ['GUANYINMA_TYPING_ENGINE']).resolve(strict=True)
    if not os.access(p,os.X_OK):raise ValueError(f'Engine not executable: {p}')
    return p
class Engine:
    def __init__(self, database: Path):
        self.process = subprocess.Popen([str(engine_path()), str(database.resolve())], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)

    def call(self, command: str, argument: str | int = ""):
        self.process.stdin.write(f"{command}\t{argument}\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise ValueError("Native typing engine exited unexpectedly: "+self.process.stderr.read())
        result = json.loads(line)
        if isinstance(result, dict) and "error" in result:
            raise ValueError(result["error"])
        return result

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.wait(timeout=10)
        self.process.stderr.close()


@dataclass(frozen=True)
class Policy:
    settle: int = 5
    page_size: int = 8
    interaction: str = "click"
    buffer: int = 10

    def validate(self):
        if not 1 <= self.settle <= self.buffer <= 10:
            raise ValueError("Require 1 <= settle <= buffer <= 10")
        if self.page_size < 1:
            raise ValueError("page size must be positive")
        if self.interaction not in ("click", "keyboard"):
            raise ValueError("interaction must be click or keyboard")


def correction_cost(rank: int, candidate: dict, index: int, size: int, policy: Policy) -> dict:
    counts = {"target_clicks": 0, "cursor_keys": 0, "candidate_open_keys": 0,
              "page_turns": rank // policy.page_size, "candidate_selections": 1, "resume_keys": 0}
    if policy.interaction == "click":
        counts["target_clicks"] = 1  # Tap target and open the list in one gesture.
    else:
        counts["cursor_keys"] = size - index
        counts["candidate_open_keys"] = 1
        counts["resume_keys"] = int(candidate["start"] + candidate["length"] < size)  # End
    return counts


def summarize_corrections(errors: list[dict]) -> tuple[int, list[dict], list[dict]]:
    """Summarize paid selection events and individual corrected characters."""
    grouped: dict[tuple[tuple[str, str], ...], dict] = {}
    characters: dict[str, dict] = {}
    total = 0
    for error in errors:
        action_count = error["action_count"]
        total += action_count
        key = tuple((change["from"], change["to"]) for change in error["changes"])
        row = grouped.setdefault(key, {
            "changes": [{"from": source, "to": target} for source, target in key],
            "events": 0,
            "actions": 0,
        })
        row["events"] += 1
        row["actions"] += action_count
        targets_in_event = set()
        for change in error["changes"]:
            target = change["to"]
            character_row = characters.setdefault(target, {
                "character": target,
                "changes": 0,
                "events": 0,
                "sources": {},
            })
            character_row["changes"] += 1
            character_row["sources"][change["from"]] = character_row["sources"].get(change["from"], 0) + 1
            targets_in_event.add(target)
        for target in targets_in_event:
            characters[target]["events"] += 1
    character_rows = []
    for row in characters.values():
        character_rows.append({
            **{key: value for key, value in row.items() if key != "sources"},
            "sources": [{"from": source, "changes": changes}
                        for source, changes in sorted(row["sources"].items(), key=lambda item: (-item[1], item[0]))],
        })
    character_rows.sort(key=lambda row: (-row["changes"], row["character"]))
    return total, list(grouped.values()), character_rows


def format_evaluation(report: dict) -> str:
    """Keep the total on the first line, followed by correction costs."""
    lines = [str(report["total_actions"]), f"額外修正動作數: {report['correction_actions']}"]
    if not report["correction_summary"]:
        lines.append("額外修正: 無")
        return "\n".join(lines)
    for row in report["correction_summary"]:
        label = "、".join(f"{change['from']}→{change['to']}" for change in row["changes"])
        lines.append(f"{label}: {row['events']} 次修正，{row['actions']} 個動作")
    lines.append("逐字修正次數:")
    for row in report["character_correction_summary"]:
        sources = "、".join(f"{source['from']}→{row['character']} {source['changes']} 次"
                           for source in row["sources"])
        lines.append(f"{row['character']}: {row['changes']} 字次（{sources}；涉及 {row['events']} 次選字）")
    return "\n".join(lines)


def evaluate(document: list[dict], database: Path, policy: Policy, *, engine_factory=None, before_correct=None) -> dict:
    policy.validate()
    counts = Counter({key: 0 for key in ("phonetic_keys", "literal_keys", "commit_keys", "target_clicks",
                                        "cursor_keys", "candidate_open_keys", "page_turns", "candidate_selections", "resume_keys")})
    errors = []
    syllables = 0
    with (engine_factory or Engine)(database) as engine:
        for block_index, block in enumerate(document):
            if not block["han"]:
                counts["literal_keys"] += len(block["text"])
                continue
            target, queries = block["text"], block["queries"]
            syllables += len(queries)
            engine.call("reset")
            offset = 0
            state = {"text": "", "segments": []}
            entered = 0
            selections = []

            def correct(limit: int, boundary="aged"):
                nonlocal state
                if before_correct is not None:
                    state, limit = before_correct(engine, limit, state, boundary)
                attempts = 0
                while True:
                    wanted = target[offset:entered]
                    if len(state["text"]) != len(wanted):
                        raise ValueError(f"Engine output length differs from readings in {wanted!r}")
                    wrong = [i for i in range(limit) if state["text"][i] != wanted[i]]
                    if not wrong:
                        return
                    attempts += 1
                    if attempts > 3 * len(wanted):
                        raise ValueError(f"Candidate corrections do not converge for {wanted!r}")
                    index = wrong[0]
                    candidates = engine.call("candidates", index)
                    choices = []
                    for rank, candidate in enumerate(candidates):
                        start, length = candidate["start"], candidate["length"]
                        if candidate["text"] != wanted[start:start + length]:
                            continue
                        absolute_start, absolute_end = offset + start, offset + start + length
                        # A partially overlapping word can cancel a previous override
                        # (e.g. 再出 → 出門 → 再出 forever). Keep prior explicit
                        # choices unless this candidate replaces their entire span.
                        if any(absolute_start < old_end and absolute_end > old_start and
                               not (absolute_start <= old_start and absolute_end >= old_end)
                               for old_start, old_end in selections):
                            continue
                        cost = correction_cost(rank, candidate, index, len(wanted), policy)
                        choices.append((sum(cost.values()), -length, rank, candidate, cost))
                    if not choices:
                        raise ValueError(f"No selectable candidate for {wanted[index]!r} ({reading(queries[offset + index])}); cannot report a successful typing cost")
                    _, _, rank, candidate, cost = min(choices, key=lambda item: item[:3])
                    before_text = state["text"]
                    before_segments = state["segments"]
                    counts.update(cost)
                    state = engine.call("select", rank)
                    changes = [
                        {"index": offset + position, "from": before, "to": expected}
                        for position, (before, after, expected) in enumerate(zip(before_text, state["text"], wanted))
                        if before != expected and after == expected
                    ]
                    if not changes:
                        raise ValueError(f"Candidate selection did not correct any target character in {wanted!r}")
                    errors.append({"block": block_index, "entered": entered, "offset": offset, "index": offset + index,
                                   "target": wanted, "before": before_text, "after": state["text"],
                                   "changes": changes, "candidate_rank": rank + 1, "candidate": candidate,
                                   "actions": cost, "action_count": sum(cost.values()),
                                   "segments_before": before_segments})
                    selections.append((offset + candidate["start"], offset + candidate["start"] + candidate["length"]))

            for entered, query in enumerate(queries, 1):
                counts["phonetic_keys"] += key_count(query)
                state = engine.call("insert", query)
                # Recheck aged characters too: late changes are never silently frozen.
                correct(max(0, entered - offset - policy.settle + 1))
                if entered - offset > policy.buffer:
                    # The production composer shifts a complete first word. Audit that
                    # whole word at the commit boundary, including younger syllables.
                    correct(state["segments"][0]["length"], "shift")
                    state = engine.call("shift")
                    popped = state["popped"]
                    if not popped or popped != target[offset:offset + len(popped)]:
                        raise ValueError("Committed text differs from target")
                    offset += len(popped)
            correct(entered - offset, "commit")  # No uncharged final tail.
            counts["commit_keys"] += 1
    correction_actions, correction_summary, character_correction_summary = summarize_corrections(errors)
    return {"total_actions": sum(counts.values()), "actions": dict(counts), "syllables": syllables,
            "corrections": len(errors), "correction_actions": correction_actions,
            "correction_summary": correction_summary,
            "character_correction_summary": character_correction_summary,
            "errors": errors, "policy": asdict(policy)}
