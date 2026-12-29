#!/usr/bin/env python3
"""Build the numeric Bigram review candidate from a verified database copy."""

import argparse
import csv
import hashlib
import os
import shutil
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


SOURCE_SHA256 = "4d6a1a8b702022d7d8b33999879f5e85276f7f31f8728f3a10cc1b4b10be4bf2"
DELTA = Path(__file__).with_name("model-delta.tsv")
ACTION_COUNTS = {
    "remove-bigram": 23649,
    "retain-bigram": 166,
    "retain-lexical-bigram": 172,
    "add-unigram": 1,
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_delta(db):
    with DELTA.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if Counter(row["action"] for row in rows) != ACTION_COUNTS:
        raise ValueError("Unexpected row counts in the model delta.")

    seen = set()
    for row in rows:
        if row["action"] == "add-unigram":
            continue
        rowid = int(row["source_rowid"])
        expected = (row["qstring"], row["previous"], row["current"], float(row["probability"]))
        original = db.execute(
            "SELECT qstring, previous, current, probability FROM bigrams WHERE rowid = ?",
            (rowid,),
        ).fetchone()
        if rowid in seen or original != expected:
            raise ValueError(f"Source Bigram does not match the delta at row {rowid}.")
        if row["action"] == "retain-bigram" and "零件" not in expected[1:3]:
            raise ValueError(f"Expected 零件 in restored Bigram at row {rowid}.")
        seen.add(rowid)
    return rows


def apply_delta(db, rows):
    removed = [(int(row["source_rowid"]),) for row in rows if row["action"] == "remove-bigram"]
    added = [
        (row["qstring"], row["current"], float(row["probability"]), float(row["backoff"]))
        for row in rows
        if row["action"] == "add-unigram"
    ]
    with db:
        db.executemany("DELETE FROM bigrams WHERE rowid = ?", removed)
        db.executemany(
            "INSERT INTO unigrams (qstring, current, probability, backoff) VALUES (?, ?, ?, ?)",
            added,
        )
        for table, expected in (("bigrams", 847734), ("unigrams", 126200)):
            if db.execute(f"SELECT count(*) FROM {table}").fetchone() != (expected,):
                raise ValueError(f"Unexpected number of rows in {table}.")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Candidate failed SQLite integrity_check.")
    db.execute("VACUUM")


def build(source, output):
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a new output path: {output}")
    with TemporaryDirectory(prefix=".numeric-bigram-review-", dir=output.parent) as directory:
        working_copy = Path(directory) / "candidate.db"
        shutil.copyfile(source, working_copy)
        if digest(working_copy) != SOURCE_SHA256:
            raise ValueError("The source does not match the reviewed KeyKey.db.")
        with closing(sqlite3.connect(working_copy)) as db:
            apply_delta(db, checked_delta(db))
        os.link(working_copy, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parameters = parser.parse_args()
    build(parameters.source, parameters.output)


if __name__ == "__main__":
    main()
