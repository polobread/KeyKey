"""Derive and verify the local Xperia Pro model from the read-only shared model."""
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory


def build(source: Path, output: Path) -> None:
    source = source.resolve(strict=True)
    output = output.resolve()
    if (output / "KeyKey.db").resolve() == source:
        raise ValueError("The generated asset must not overwrite the shared model.")
    output.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="unigram-", dir=output) as temporary:
        stripped = Path(temporary) / "KeyKey.db"
        read_only = source.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(read_only, uri=True)) as original, closing(
            sqlite3.connect(stripped)
        ) as candidate:
            original.backup(candidate)
            with candidate:
                candidate.execute("DELETE FROM bigrams")
            candidate.execute("VACUUM")
            if candidate.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("The local model failed SQLite integrity_check.")
            if candidate.execute("SELECT count(*) FROM bigrams").fetchone() != (0,):
                raise ValueError("The local model still contains Bigram data.")
            query = "SELECT qstring, current, probability, backoff FROM unigrams ORDER BY rowid"
            if any(a != b for a, b in zip(
                original.execute(query), candidate.execute(query), strict=True
            )):
                raise ValueError("An Unigram entry or its order changed.")

        with stripped.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        descriptor = Path(temporary) / "KeyKey.db.sha256"
        descriptor.write_text(digest + "\n", encoding="ascii")
        stripped.replace(output / stripped.name)
        descriptor.replace(output / descriptor.name)
    print(f"Local Unigram-only model: {output / 'KeyKey.db'} ({digest})")


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
