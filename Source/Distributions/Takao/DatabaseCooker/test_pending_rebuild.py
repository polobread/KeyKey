import json
from pathlib import Path, PureWindowsPath
import tempfile
import unittest
from unittest.mock import patch

from smart_mandarin_model import file_sha256, verify_source_hashes

_read_text = Path.read_text
_relative_to = Path.relative_to


def windows_read_text(path, encoding=None, errors=None, **kwargs):
    return _read_text(path, encoding=encoding or "cp1252", errors=errors, **kwargs)


def windows_relative_to(path, *other, **kwargs):
    return PureWindowsPath(*_relative_to(path, *other, **kwargs).parts)


class PendingRebuildTests(unittest.TestCase):
    @patch.object(Path, "read_text", windows_read_text)
    @patch.object(Path, "relative_to", windows_relative_to)
    def test_old_model_is_buildable_only_for_exact_documented_rejected_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "DataSource/AISyntheticBigram"
            data.mkdir(parents=True)
            names = ["protected.txt", "common.tsv", "search.txt", "accepted.tsv", "review.tsv", "search-trend-reading-overrides.tsv"]
            for name in names: (data / name).write_text("old")
            sources = {"training_articles": [],
                "protected_characters": {"file": "protected.txt", "sha256": file_sha256(data / "protected.txt")},
                "unigram_supplement": {"file": "common.tsv", "sha256": file_sha256(data / "common.tsv")},
                "search_trend_unigram": {"source_file": "search.txt", "source_sha256": file_sha256(data / "search.txt"),
                    "file": "accepted.tsv", "sha256": file_sha256(data / "accepted.tsv"),
                    "review_file": "review.tsv", "review_sha256": file_sha256(data / "review.tsv"),
                    "reading_overrides_sha256": file_sha256(data / "search-trend-reading-overrides.tsv")}}
            collection_key = "DataSource/chichi77Collection/phrase.taiwan.tsv"
            collection_source = root / collection_key
            collection_source.parent.mkdir()
            collection_source.write_text("old", encoding="utf-8")
            collection = {"files": [{"file": collection_source.name, "sha256": file_sha256(collection_source)}]}
            for entry in ("report", "validation", "overrides", "list", "skipped", "search_presence"):
                artifact = data / f"collection-{entry}.tsv"
                artifact.write_text("old", encoding="utf-8")
                collection[f"{entry}_file"] = artifact.name
                collection[f"{entry}_sha256"] = file_sha256(artifact)
            sources["collection_unigram_supplement"] = collection
            manifest = {"sources": sources, "canonical_database_sha256": "old-db-sha"}
            report = data / "cooker-report.json"
            report.write_text(json.dumps({"sources": [], "note": "中文詞庫"}, ensure_ascii=False), encoding="utf-8")
            manifest["rebuild"] = {"cooker_report_file": report.name,
                                   "cooker_report_sha256": file_sha256(report)}
            path = data / "manifest.json"
            search_key = "DataSource/AISyntheticBigram/search.txt"
            search_source = root / search_key
            search_source.write_text("new words rejected by the benchmark", encoding="utf-8")
            collection_source.write_text("new collection words rejected by the benchmark", encoding="utf-8")
            with self.assertRaises(ValueError): verify_source_hashes(manifest, path)
            audit = data / "rebuild-review/latest.json"
            audit.parent.mkdir()
            review = {"decision": "rejected", "before_sha256": "old-db-sha",
                "reason": "超過門檻，保留原詞庫",
                "inputs": {
                    search_key: file_sha256(search_source),
                    collection_key: file_sha256(collection_source),
                }}
            audit.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(verify_source_hashes(manifest, path), review["inputs"])
            review["before_sha256"] = "some-other-db"
            audit.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError): verify_source_hashes(manifest, path)
            review["before_sha256"] = "old-db-sha"
            audit.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
            for source in (search_source, collection_source):
                with self.subTest(source=source.name):
                    recorded = source.read_bytes()
                    source.write_text("another unreviewed edit", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "changed since rejected"):
                        verify_source_hashes(manifest, path)
                    source.write_bytes(recorded)

            unrecorded_phrase = collection_source.with_name("phrase.extra.tsv")
            unrecorded_phrase.write_text("an unreviewed source file", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collection sources differ"):
                verify_source_hashes(manifest, path)


if __name__ == "__main__":
    unittest.main()
