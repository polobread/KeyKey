#!/usr/bin/env python3
"""Materialize the reviewed KeyKey candidate from its fixed, scored rows."""
import argparse
from contextlib import closing
import gzip
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DB_FILE = "Source/Distributions/Takao/CookedDatabase/KeyKey.db"
MODEL_TABLES = {
    "unigrams": ("qstring", "current", "probability", "backoff"),
    "bigrams": ("qstring", "previous", "current", "probability"),
}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def encode_row(row):
    fields = [{"real": value.hex()} if isinstance(value, float) else value for value in row]
    return (json.dumps(fields, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def decode_row(line):
    return tuple(float.fromhex(value["real"]) if isinstance(value, dict) else value
                 for value in json.loads(line))


def schema_hash(db):
    schema = sha256()
    for row in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"):
        schema.update(encode_row(row))
    return schema.hexdigest()


def table_records(db):
    tables = {}
    for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
        quoted = '"' + name.replace('"', '""') + '"'
        table_hash = sha256()
        count = 0
        for row in db.execute(f"SELECT rowid,* FROM {quoted} ORDER BY rowid"):
            table_hash.update(encode_row(row))
            count += 1
        tables[name] = {"rows": count, "sha256": table_hash.hexdigest()}
    return tables


def materialize_seed(output, meta, explicit, fetch):
    base = explicit or ROOT / DB_FILE
    expected = meta["base_database_sha256"]
    if base.is_file() and digest(base) == expected:
        return base
    if explicit:
        raise ValueError("Supplied seed DB hash differs from the reviewed input")
    ref = meta["base_revision"]
    if not re.fullmatch(r"[0-9a-f]{40}", ref):
        raise ValueError("Invalid pinned seed commit")
    if fetch:
        subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", ref], cwd=ROOT, check=True)
    seed = output / "pinned-seed.db"
    with seed.open("xb") as stream:
        subprocess.run(["git", "show", f"{ref}:{DB_FILE}"], cwd=ROOT, stdout=stream, check=True)
    if digest(seed) != expected:
        raise ValueError("Pinned seed DB hash differs from the reviewed input")
    return seed


def import_table(db, table, columns, archive):
    placeholders = ",".join("?" for _ in range(len(columns) + 1))
    db.execute(f"DELETE FROM {table}")
    with gzip.open(archive, "rb") as stream:
        db.executemany(
            f"INSERT INTO {table}(rowid,{','.join(columns)}) VALUES ({placeholders})",
            map(decode_row, stream),
        )


def materialize_candidate(seed, output, reviewed):
    snapshots = reviewed["archives"]
    if snapshots.keys() != MODEL_TABLES.keys():
        raise ValueError("The reviewed snapshot must contain Unigram and Bigram tables")
    for table, record in snapshots.items():
        if record["file"] != f"approved-{table}.jsonl.gz" or digest(HERE / record["file"]) != record["sha256"]:
            raise ValueError(f"Snapshot archive hash mismatch: {table}")

    staged = output / ".candidate.db"
    shutil.copyfile(seed, staged)
    try:
        with closing(sqlite3.connect(staged)) as db:
            if schema_hash(db) != reviewed["schema_sha256"]:
                raise ValueError("Candidate schema differs from the approved database")
            with db:
                for table, columns in MODEL_TABLES.items():
                    import_table(db, table, columns, HERE / snapshots[table]["file"])
            db.execute("VACUUM")
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("SQLite integrity check failed")
            actual = table_records(db)
            expected = reviewed["tables"]
            if actual.keys() != expected.keys():
                raise ValueError("Candidate tables differ from the approved database")
            for table, record in actual.items():
                if record != expected[table]:
                    raise ValueError(f"Candidate data differs from the approved database: {table}")
        database = output / "KeyKey.db"
        os.replace(staged, database)
    finally:
        staged.unlink(missing_ok=True)
    return database, actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base", type=Path, help="verified pinned seed DB copy")
    parser.add_argument("--fetch-pinned-base", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "inputs.json").read_text(encoding="utf-8"))
    reviewed = meta["approved_snapshot"]
    args.output.mkdir()
    seed = materialize_seed(args.output, meta, args.base, args.fetch_pinned_base)
    database, tables = materialize_candidate(seed, args.output, reviewed)
    report = {
        "status": "verified",
        "approved_database_sha256": reviewed["database_sha256"],
        "database_sha256": digest(database),
        "schema_sha256": reviewed["schema_sha256"],
        "tables": tables,
    }
    (args.output / "candidate-verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Reviewed candidate verified: {tables['unigrams']['rows']} Unigrams, "
          f"{tables['bigrams']['rows']} Bigrams, {len(tables)} exact table hashes")


if __name__ == "__main__":
    main()
