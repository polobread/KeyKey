"""Config inheritance and portable path origins, independent of the working directory."""
from copy import deepcopy
from pathlib import Path
import json

SOURCE_KEYS = ("collision_counts", "collision_mappings", "lexicon_overrides")
INPUT_KEYS = ("seed_database", "reference_database", *SOURCE_KEYS)
VALIDATION_PATHS = ("glob", "corrections", "reading_overrides", "reading_frequencies",
                    "core_characters", "ranked_characters")
SOURCE_VALIDATION_PATHS = set(VALIDATION_PATHS) - {"glob", "corrections"}


def path_fields(config):
    """Yield mutable path fields and their source-root role; plugin options are opaque."""
    for key in INPUT_KEYS:
        if config.get(key):
            yield config, key, key in SOURCE_KEYS
    for key, value in config.get("raw_lexicon", {}).items():
        if isinstance(value,str):yield config["raw_lexicon"], key, True
    for spec in config.get("raw_lexicon", {}).get("supplements", []):
        yield spec,"path",True
    for key, value in config.get("paths", {}).items():
        if value:
            yield config["paths"], key, False
    for key, value in config.get("rules", {}).items():
        if value:
            yield config["rules"], key, False
    for index, _ in enumerate(config.get("source_word_globs", [])):
        yield config["source_word_globs"], index, True
    for spec in config.get("lexicon_sources", []):
        for key in ("glob", "path"):
            if spec.get(key):
                yield spec, key, True
    for key in ("unigram", "bigram"):
        if config.get("corpus_statistics", {}).get(key):
            yield config["corpus_statistics"], key, True
    for spec in config.get("training_sources", []):
        for key in ("glob", "original_directory", "prose_jsonl"):
            if spec.get(key):
                yield spec, key, True
    for key in VALIDATION_PATHS:
        if config.get("validation", {}).get(key):
            yield config["validation"], key, key in SOURCE_VALIDATION_PATHS
    for key in ("source_corpus", "input_run", "label_rules", "baseline_run", "noise_cache", "prior_reference_run", "audit_reference_run"):
        if config.get("context_model", {}).get(key):
            yield config["context_model"], key, False
    for key in ("crate", "cache_root"):
        spec=config.get("context_model", {}).get("native_context", {})
        if spec.get(key):yield spec,key,False
    for key in ("crate", "cache_root"):
        if config.get("native_engine", {}).get(key):
            yield config["native_engine"], key, False
    for key in ("engine", "output_root", "source_root", "candidate_database"):
        if config.get("runtime", {}).get(key):
            yield config["runtime"], key, False


def merge_config(base, overrides):
    result = deepcopy(base)
    for key, value in overrides.items():
        result[key] = (merge_config(result[key], value)
                       if isinstance(value, dict) and isinstance(result.get(key), dict)
                       else deepcopy(value))
    return result


def load_config(path, seen=None):
    path = Path(path).resolve()
    seen = set() if seen is None else seen
    if path in seen:
        raise ValueError("Cyclic config inheritance: " + str(path))
    seen.add(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Config must be a JSON object: " + str(path))
    parent = data.pop("extends", None)
    # Resolve each file's own paths before merging, preserving inherited origins.
    for container, key, _ in path_fields(data):
        value = container[key]
        if not isinstance(value, str):
            raise ValueError("Config paths must be strings: " + str(key))
        if ("$" + "{") not in value:
            container[key] = str((path.parent / value).resolve())
    if parent:
        inherited = load_config(path.parent / parent, seen)
        files = inherited["_config_files"]
        data = merge_config(inherited, data)
    else:
        files = []
    data["_config_files"] = [*files, str(path)]
    return data


def source_override(config, original, replacement):
    """Rebase training/lexical inputs only; reference/holdout stay fixed."""
    original, replacement = Path(original).resolve(), Path(replacement).resolve()
    for container, key, is_source in path_fields(config):
        value = container[key]
        if is_source and ("$" + "{") not in value:
            path = Path(value)
            if path.is_relative_to(original):
                container[key] = str(replacement / path.relative_to(original))
