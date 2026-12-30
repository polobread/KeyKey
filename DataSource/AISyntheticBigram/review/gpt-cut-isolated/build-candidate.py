#!/usr/bin/env python3
"""Build the GPT-cut review candidate in a fresh directory from the checked-out Rust tool."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DB_FILE = "Source/Distributions/Takao/CookedDatabase/KeyKey.db"
ARTICLES = ROOT / "DataSource/AISyntheticArticles"

def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()

def verify_inputs(meta):
    for name, expected in meta["inputs"].items():
        path = HERE / name
        actual = (sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
                  if path.suffix == ".tsv" else digest(path))
        if actual != expected:
            raise ValueError(f"Review input hash mismatch: {name}")
    training = meta["training"]
    cuts = ARTICLES / "gpt-cut-articles-seed"
    for version, total in training["articles"].items():
        originals = sorted((ARTICLES / f"typing-articles-v{version}-seed").glob("tw-*.md"))
        actual = sha256()
        for original in originals:
            draft = (cuts / original.name).read_text(encoding="utf-8")
            actual.update(original.name.encode())
            actual.update(draft.encode())
        if len(originals) != total or actual.hexdigest() != training["hashes"][version]:
            raise ValueError(f"GPT training article roster differs for v{version}")

def materialize_seed(output, meta, explicit, fetch):
    base = explicit or ROOT / DB_FILE
    if base.is_file() and digest(base) == meta["base_database_sha256"]:
        return base
    if explicit:
        raise ValueError("Supplied seed DB hash differs from the review input")
    ref = meta["base_revision"]
    if not re.fullmatch(r"[0-9a-f]{40}", ref):
        raise ValueError("Invalid pinned seed commit")
    if fetch:
        subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", ref], cwd=ROOT, check=True)
    seed = output / "pinned-seed.db"
    with seed.open("xb") as stream:
        subprocess.run(["git", "show", f"{ref}:{DB_FILE}"], cwd=ROOT, stdout=stream, check=True)
    if digest(seed) != meta["base_database_sha256"]:
        raise ValueError("Pinned seed DB hash differs from the review input")
    return seed

def read_roster():
    with gzip.open(HERE / "unigrams.tsv.gz", "rt", encoding="utf-8") as stream:
        for line in stream:
            query, word, p, backoff = line.removesuffix("\n").split("\t")
            yield query, word, float(p), float(backoff)

def verify_counts(db, rows):
    for name in ("unigrams", "bigrams"):
        actual = db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        if actual != rows[name]:
            raise ValueError(f"Unexpected {name} count: {actual} (expected {rows[name]})")

def apply_overlay(db, expected):
    updates = {
        "add-unigram": "INSERT INTO unigrams(qstring,current,probability,backoff) VALUES (?1,?3,?4,0)",
        "set-unigram": "UPDATE unigrams SET probability=?4 WHERE qstring=?1 AND current=?3",
        "set-bigram": "UPDATE bigrams SET probability=?4 WHERE qstring=?1 AND previous=?2 AND current=?3",
    }
    changed = Counter()
    with (HERE / "reviewed-overlay.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            operation = row["action"]
            params = (row["qstring"], row["previous"], row["current"], float(row["probability"]))
            if db.execute(updates[operation], params).rowcount != 1:
                raise ValueError(f"Overlay row did not identify exactly one entry: {row}")
            changed[operation] += 1
    if changed != {"add-unigram": expected["new_unigrams"],
                   "set-unigram": expected["unigram_scores"],
                   "set-bigram": expected["bigram_scores"]}:
        raise ValueError(f"Overlay counts differ from the reviewed experiment: {changed}")

def semantic_hash(db):
    result = sha256()
    for name, fields, keys in (
        ("unigrams", "qstring,current,probability,backoff", 2),
        ("bigrams", "qstring,previous,current,probability", 3),
    ):
        result.update(f"{name}\n".encode())
        order = ",".join(fields.split(",")[:keys])
        for row in db.execute(f"SELECT {fields} FROM {name} ORDER BY {order}"):
            payload = (*row[:keys], *(round(value * 100_000_000) for value in row[keys:]))
            result.update((json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    return result.hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-builder", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base", type=Path, help="verified pinned seed DB copy")
    parser.add_argument("--fetch-pinned-base", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "inputs.json").read_text(encoding="utf-8"))
    verify_inputs(meta)
    args.output.mkdir()
    seed = materialize_seed(args.output, meta, args.base, args.fetch_pinned_base)
    roster = args.output / "roster.db"
    shutil.copyfile(seed, roster)
    with closing(sqlite3.connect(roster)) as db, db:
        db.execute("DELETE FROM unigrams")
        db.executemany("INSERT INTO unigrams VALUES (?,?,?,?)", read_roster())
    pairs = args.output / "gpt-pairs.jsonl"
    with gzip.open(HERE / "gpt-pairs.jsonl.gz", "rb") as source, pairs.open("xb") as stream:
        shutil.copyfileobj(source, stream)
    database = args.output / "KeyKey.db"
    subprocess.run([args.rust_builder.resolve(), "aligned", roster, pairs, database, "1000", "1"], check=True)
    expected = meta["candidate"]
    with closing(sqlite3.connect(database)) as db, db:
        verify_counts(db, meta["aligned_rows"])
        apply_overlay(db, meta["review"])
        verify_counts(db, expected)
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("SQLite integrity check failed")
        actual = semantic_hash(db)
        if actual != expected["semantic_sha256"]:
            raise ValueError(f"Candidate semantic hash mismatch: {actual}")
    print(f"GPT review candidate: {expected['unigrams']} Unigrams, {expected['bigrams']} Bigram rows, semantic SHA-256 {actual}")

if __name__ == "__main__":
    main()
