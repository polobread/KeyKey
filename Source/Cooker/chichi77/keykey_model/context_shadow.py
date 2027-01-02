"""Observe real native composition without applying AI proposals to the engine (MIT)."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import glob, json, os
from . import replay
from .context_data import family_index, window
from .readings import Lexicon, load_document_with_name_positions, query_for_reading, reading
from .scoring import character_positions, exclude_position_actions
from .logging import digest


def observe(document, database, policy, excluded, groups, radius, barriers=None):
    """One decision per position when aged, or at the last available tail input."""
    index = family_index(groups)
    barriers = excluded if barriers is None else barriers
    family_queries = {query_for_reading(g["reading"]) for g in groups}
    han_blocks = [(i, b) for i, b in enumerate(document) if b["han"]]
    samples = []
    skipped = Counter()
    original = replay.Engine

    class Observer(original):
        def __init__(self, db):
            super().__init__(db)
            self.block_number = -1

        def call(self, command, argument=""):
            result = super().call(command, argument)
            if command == "reset":
                self.block_number += 1
                self.block_index, self.block = han_blocks[self.block_number]
                self.offset = self.entered = 0
                self.seen = set()
                self.protected = set()
                self.last_candidates = []
            elif command == "candidates":
                self.last_candidates = result
            elif command == "select":
                candidate = self.last_candidates[int(argument)]
                self.protected.update(range(self.offset+candidate["start"],
                                            self.offset+candidate["start"]+candidate["length"]))
            elif command == "shift":
                self.offset += len(result["popped"])
                # Native shift fixes the following word. Never shadow-edit it.
                if result["segments"]:
                    self.protected.update(range(self.offset, self.offset+result["segments"][0]["length"]))
            elif command == "insert":
                self.entered += 1
                limit = max(0, self.entered-self.offset-policy.settle+1)
                if self.entered == len(self.block["queries"]):
                    limit = len(result["text"])
                if self.entered-self.offset > policy.buffer and result["segments"]:
                    limit = max(limit, result["segments"][0]["length"])
                for local in range(min(limit, len(result["text"]))):
                    absolute = self.offset+local
                    if absolute in self.seen:
                        continue
                    self.seen.add(absolute)
                    label = self.block["text"][absolute]
                    baseline = result["text"][local]
                    query=self.block["queries"][absolute]
                    group=index.get((query,baseline))
                    if group is None:
                        if self.block["queries"][absolute] in family_queries:
                            skipped["outside_family_winner"] += 1
                        continue
                    if (self.block_index, absolute) in excluded:
                        skipped["excluded_target"] += 1
                        continue
                    if absolute in self.protected:
                        skipped["fixed_or_explicit_selection"] += 1
                        continue
                    if self.block["queries"][absolute] != query_for_reading(groups[group]["reading"]):
                        skipped["different_reading"] += 1
                        continue
                    if label not in groups[group]["characters"]:
                        # Include wrong-to-wrong proposals involving a third
                        # homophone; never use gold membership to hide them.
                        skipped["observed_target_outside_family"] += 1
                    # Names are barriers, not usable lexical context.
                    left, right = max(0, local-radius), min(len(result["text"]), local+radius+1)
                    for j in range(local-1, left-1, -1):
                        if (self.block_index, self.offset+j) in barriers:
                            left = j+1
                            break
                    for j in range(local+1, right):
                        if (self.block_index, self.offset+j) in barriers:
                            right = j
                            break
                    visible = result["text"][left:right]
                    samples.append({"block": self.block_index, "position": absolute,
                                    "entered": self.entered, "offset": self.offset,
                                    "group": group, "label": label, "baseline": baseline,
                                    "context": window(visible, local-left, radius),
                                    "visible_preview": visible, "split": "regression",
                                    "novel": False})
            return result

    replay.Engine = Observer
    try:
        report = replay.evaluate(document, database, policy)
    finally:
        replay.Engine = original
    return report, samples, dict(skipped)


def regression(config, output, log, engine=None, database=None):
    from .native_engine import prepare as prepare_engine
    from .validation import prepare as prepare_articles
    repo = Path(__file__).resolve().parents[4]
    env = SimpleNamespace(config=config, output=output, log=log, repo=repo,
                          engine=Path(engine) if engine else None,
                          reference_db=Path(config["reference_database"]),
                          path=lambda p: Path(p), resolve_string=lambda p: p,
                          write_json=lambda n, v: (output/n).write_text(json.dumps(v, ensure_ascii=False, indent=2)+"\n"))
    prepare_engine(env)
    os.environ["GUANYINMA_TYPING_ENGINE"] = str(env.engine)
    paths = prepare_articles(env)
    cfg = config["validation"]
    lexicon = Lexicon(env.reference_db, reading_frequencies=Path(cfg["reading_frequencies"]),
                      overrides=Path(cfg["reading_overrides"]))
    documents = []
    masks = []
    name_barriers = []
    for path in paths:
        doc, names = load_document_with_name_positions(path, lexicon)
        documents.append(doc)
        name_barriers.append(names)
        masks.append(names | character_positions(doc, set(cfg["exclude_characters"])))
    (output/"shadow-frozen-inputs.json").write_text(json.dumps(
        [{"id": p.stem, "blocks": doc, "excluded": sorted(mask), "name_barriers": sorted(barrier)} for p, doc, mask, barrier in zip(paths, documents, masks, name_barriers)],
        ensure_ascii=False)+"\n")
    databases = {"formal": env.reference_db}
    if database and Path(database).resolve() != env.reference_db.resolve():
        databases["candidate"] = Path(database).resolve(strict=True)
    result = {}
    for label, db in databases.items():
        before = digest(db)
        reports = []
        samples = []
        skipped = Counter()
        audit = Counter()
        for n, (path, doc, mask, barriers) in enumerate(zip(paths, documents, masks, name_barriers), 1):
            report, rows, omissions = observe(doc, db, replay.Policy(**cfg["policy"]),
                                             mask, config["context_model"]["groups"],
                                             config["context_model"]["radius"], barriers)
            filtered = exclude_position_actions(report, doc, mask, "person_name_and_character")
            reports.append({"id": path.stem, "total_actions": filtered["total_actions"],
                            "correction_actions": filtered["correction_actions"]})
            for event in filtered["errors"]:
                for change in event["changes"]:
                    if len(change["from"]) == len(change["to"]) == 1:
                        audit[reading(doc[event["block"]]["queries"][change["index"]]) + ":" + change["from"]+"→"+change["to"]] += 1
            for row in rows:
                row["article"] = path.stem
            samples.extend(rows)
            skipped.update(omissions)
            if n % 10 == 0 or n == len(paths):
                log.progress(label+" native shadow replay", n, len(paths))
        if digest(db) != before:
            raise ValueError("Read-only replay DB changed")
        result[label] = {"database": str(db), "database_sha256": before, "samples": samples,
                         "skipped": dict(skipped), "articles": reports,
                         "baseline_actions": sum(r["total_actions"] for r in reports),
                         "baseline_correction_actions": sum(r["correction_actions"] for r in reports),
                         "other_confusions": [{"reading_and_pair": k, "occurrences": v} for k,v in audit.most_common()]}
    (output/"shadow-samples.json").write_text(json.dumps(result, ensure_ascii=False)+"\n")
    return result
