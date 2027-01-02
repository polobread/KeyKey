"""Action-aware prerequisite checks, with every resolved input logged before work."""
import glob
import math
import os
from pathlib import Path
from .logging import digest


def inspect(env, plan):
    kinds = {item["type"] for item, _ in plan}
    checking = env.action == "check"
    validating = env.action == "validate" or "validation" in kinds
    if env.action=="validate":
        from .validation import restore_source_inputs
        restore_source_inputs(env)
    files = set()
    rosters = []
    if 'pruning' in kinds and env.rules.get('bigram_readings') is not None:
        from .reading_families import validate_policy
        validate_policy(env.rules['bigram_readings'],env.rules['training_readings'])

    def file(value):
        path = env.path(value)
        if not path.is_file():
            raise ValueError("Missing required input: " + str(path))
        env.log.path("READ", path)
        files.add(str(path))
        return path

    def roster(pattern, label):
        resolved = env.resolve_string(pattern)
        paths = sorted(map(Path, glob.glob(resolved)))
        if not paths:
            raise ValueError("Empty " + label + " pattern: " + resolved)
        for path in paths:
            file(str(path))
        rosters.append({"role": label, "pattern": resolved, "files": len(paths)})
        env.log.emit("INPUT ROSTER " + label + ": " + str(len(paths)) + " / " + resolved)
        return paths

    for value in env.config.get("paths", {}).values():
        if glob.has_magic(env.resolve_string(value)):
            roster(value, "plugin-input")
        else:
            file(value)
    if kinds & {"lexicon", "integrity"} or env.action == "validate":
        file(str(env.seed))
    if kinds & {"generation", "validation"} or env.action == "validate":
        file(str(env.reference_db))
    if "lexicon" in kinds:
        if not env.config.get("raw_lexicon"):raise ValueError("Missing raw_lexicon source registry; frozen roster builds are unsupported")
        for key in ("collision_counts", "collision_mappings", "lexicon_overrides"):
            if env.config.get(key):
                file(env.config[key])
        for spec in env.config.get("lexicon_sources", []):
            roster(spec.get("glob", spec.get("path", "")), "lexicon")
    if kinds & {"raw_sources","lexicon","training_vocabulary"}:
        for key,value in env.config["raw_lexicon"].items():
            if isinstance(value,str):file(value)
        for spec in env.config["raw_lexicon"]["supplements"]:file(spec["path"])
    env.source_word_paths = []
    if "generation" in kinds:
        for pattern in env.config["source_word_globs"]:
            env.source_word_paths.extend(roster(pattern, "source-word"))
    if "corpus" in kinds:
        if env.config.get("corpus_statistics"):
            if "company_unigrams" not in kinds:
                raise ValueError("Counted corpus requires the post-pruning company Unigram stage")
            for value in env.config["corpus_statistics"].values():file(value)
            from .corpus_statistics import configured
            configured(env)
        identifiers, article_ids, registered = set(), set(), set()
        import re
        for spec in env.config["training_sources"]:
            identifier = spec.get("id", "")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", identifier) or identifier in identifiers:
                raise ValueError("Invalid/duplicate training source ID: " + identifier)
            identifiers.add(identifier)
            if spec.get("role") != "training":
                raise ValueError("Every training source must declare role=training")
            paths = roster(spec["glob"], "training:" + identifier)
            for path in paths:
                if path.resolve() in registered or path.stem in article_ids:
                    raise ValueError("Duplicate training article: " + str(path))
                if path.stem.startswith("tw-corpus-"):
                    raise ValueError("Validation article in training roster: " + str(path))
                registered.add(path.resolve())
                article_ids.add(path.stem)
                if spec.get("original_directory"):
                    file(str(env.path(spec["original_directory"]) / path.name))
            if spec.get("prose_jsonl"):
                file(spec["prose_jsonl"])
    # Build also requires held-out inputs for the training-overlap guard, but
    # does not require or execute the native evaluator.
    if validating or "corpus" in kinds:
        cfg = env.config.get("validation", {})
        if cfg.get("glob"):
            paths = roster(cfg["glob"], "validation")
            if len(paths) != cfg["expected_count"] or len({p.stem for p in paths}) != len(paths):
                raise ValueError("Invalid validation roster")
        elif validating:
            raise ValueError("Missing validation roster")
        if cfg.get("corrections"):
            file(cfg["corrections"])
        if validating:
            for key in ("reading_overrides", "reading_frequencies", "core_characters", "ranked_characters"):
                if key=="reading_frequencies":
                    if "raw_sources" in kinds:continue
                    if hasattr(env,"generated_reading_frequencies"):
                        file(str(env.generated_reading_frequencies));continue
                file(cfg[key])
    native = None
    if validating or (checking and "validation" in kinds):
        from .native_engine import prepare
        native = prepare(env, check_only=checking)
        if env.engine is not None:file(str(env.engine))
    if env.action == "validate":
        if env.current is None:
            raise ValueError("validate requires a candidate database")
        if env.current in (env.reference_db, env.seed):
            raise ValueError("validate expects an isolated candidate, not the formal/reference DB")
        file(str(env.current))
    return {"action": env.action, "input_files": len(files), "rosters": rosters,
            "engine_required": validating, "native_engine": native, "model_written": False,
            "generated_artifacts": ["sources/cin-character-reading-frequencies.tsv","sources/unigram-metadata.json","sources/unigrams.tsv.gz"] if "raw_sources" in kinds else []}
