"""Pronunciation and input segmentation; migrated from the MIT typing evaluator."""
from __future__ import annotations
from pathlib import Path
import json,sqlite3
from .names import name_marker_parts
REPO=Path(__file__).resolve().parents[4]
READING_OVERRIDES=REPO/'DataSource/AISyntheticBigram/reading-overrides.tsv'
CIN_READING_FREQUENCIES=REPO/'DataSource/CINReadingFrequency/cin-character-reading-frequencies.tsv'
CONSONANTS = " ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙ"
MEDIALS = " ㄧㄨㄩ"
VOWELS = " ㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦ"
TONES = " ˊˇˋ˙"
class ClosingConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try:return super().__exit__(*args)
        finally:self.close()
def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,factory=ClosingConnection)
def han(character: str) -> bool:
    return any(low <= ord(character) <= high for low, high in
               ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x323AF)))


def reading(query: str) -> str:
    if len(query) != 2 or any(not 48 <= ord(c) <= 126 for c in query):
        raise ValueError(f"Invalid syllable query: {query!r}")
    order = ord(query[0]) - 48 + (ord(query[1]) - 48) * 79
    if not 0 < order < 6160:
        raise ValueError(f"Invalid syllable query: {query!r}")
    return (CONSONANTS[order % 22] + MEDIALS[order // 22 % 4]
            + VOWELS[order // 88 % 14] + TONES[order // 1232]).replace(" ", "")


def query_for_reading(value: str) -> str:
    order = 0
    used = set()
    for character in value:
        for group, (symbols, scale) in enumerate(((CONSONANTS, 1), (MEDIALS, 22), (VOWELS, 88), (TONES, 1232))):
            if character != " " and character in symbols:
                if group in used:
                    raise ValueError(f"Invalid reading: {value}")
                used.add(group)
                order += symbols.index(character) * scale
                break
        else:
            raise ValueError(f"Invalid reading: {value}")
    query = chr(48 + order % 79) + chr(48 + order // 79)
    if not used or not (used - {3}) or reading(query) != value:
        raise ValueError(f"Invalid reading: {value}")
    return query


def key_count(query: str) -> int:
    value = reading(query)
    return len(value) + (0 if value[-1] in TONES[1:] else 1)


class Lexicon:
    """Freeze text→readings using a reference unigram model, never the tested bigrams."""
    def __init__(self, path: Path, input_path: Path | None = None,
                 reading_frequencies: Path | None = CIN_READING_FREQUENCIES, overrides: Path | None = READING_OVERRIDES):
        from .reading_frequencies import load as load_cin_frequencies
        words = {}
        with connect(path) as db:
            for query, text, score in db.execute("SELECT qstring,current,probability FROM unigrams ORDER BY rowid"):
                if text and all(han(c) for c in text) and len(query) == 2 * len(text):
                    words.setdefault(text, []).append((query, score))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='Mandarin-bpmf-cin'").fetchone():
                unknown = db.execute("SELECT probability FROM unigrams WHERE qstring='*'").fetchone()[0]
                for query, text in db.execute('SELECT key,value FROM "Mandarin-bpmf-cin" ORDER BY rowid'):
                    if len(text) == 1 and han(text) and len(query) == 2:
                        entries = words.setdefault(text, [])
                        if not any(existing == query for existing, _ in entries):
                            entries.append((query, unknown))
        manual_words = set()
        if overrides is not None and overrides.exists():
            for line_number, raw in enumerate(overrides.read_text(encoding="utf-8").splitlines(), 1):
                if not raw.strip() or raw.startswith("詞\t"):
                    continue
                fields = raw.split("\t")
                if len(fields) < 2:
                    raise ValueError(f"{overrides}:{line_number}: expected word and readings")
                word, readings = fields[:2]
                syllables = readings.split()
                if len(syllables) != len(word) or not word or not all(han(character) for character in word):
                    raise ValueError(f"{overrides}:{line_number}: reading length does not match word")
                query = "".join(query_for_reading(value) for value in syllables)
                # A deliberate typing convention outranks statistical
                # segmentation, while the language model still retains every
                # alternative pronunciation.
                words.setdefault(word, []).insert(0, (query, 1.0))
                manual_words.add(word)
        # The composer inserts one syllable at a time. Some dictionary phrases
        # contain a reading (usually a neutral tone) that has no standalone
        # syllable row, so that spelling cannot actually be entered. Exclude
        # those phrase readings when freezing the reference pronunciation and
        # let segmentation use a typeable character reading instead.
        if input_path is None:
            input_queries = {query for text, entries in words.items() if len(text) == 1
                             for query, _ in entries}
        else:
            with connect(input_path) as db:
                input_queries = {query for query, text in
                                 db.execute("SELECT qstring,current FROM unigrams WHERE length(current)=1")
                                 if len(query) == 2}
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='Mandarin-bpmf-cin'").fetchone():
                    input_queries.update(query for query, in
                                         db.execute('SELECT key FROM "Mandarin-bpmf-cin" WHERE length(value)=1')
                                         if len(query) == 2)
        self.words = {
            text: [(query, score) for query, score in entries
                   if all(query[i:i + 2] in input_queries for i in range(0, len(query), 2))]
            for text, entries in words.items()
        }
        self.words = {text: entries for text, entries in self.words.items() if entries}
        self.max_length = max(map(len, self.words), default=1)
        self.reading_frequency_source = Path(reading_frequencies).resolve() if reading_frequencies is not None else None
        self.character_fallback_readings = {}
        if self.reading_frequency_source is not None:
            frequencies = {}
            for row in load_cin_frequencies(self.reading_frequency_source):
                frequencies.setdefault(row["character"], {})[row["qstring"]] = row["target_count"]
            for character, entries in self.words.items():
                if len(character) != 1 or character in manual_words or character not in frequencies:
                    continue
                candidates = [(frequencies[character][query], score, query)
                              for query, score in entries if query in frequencies[character]]
                if candidates:
                    # Table counts first; reference probability breaks ties.
                    # Keep statistical segmentation and phrase readings intact.
                    self.character_fallback_readings[character] = max(
                        candidates, key=lambda item: item[:2])[2]

    def segment(self, text: str, queries: list[str] | None = None) -> list[dict]:
        best = [(float("-inf"), None)] * (len(text) + 1)
        best[0] = (0.0, None)
        for end in range(1, len(text) + 1):
            for start in range(max(0, end - self.max_length), end):
                word = text[start:end]
                for query, score in self.words.get(word, ()):
                    if queries is not None and query != "".join(queries[start:end]):
                        continue
                    total = best[start][0] + score
                    if total > best[end][0]:
                        best[end] = (total, {"start": start, "length": end - start, "text": word, "query": query})
        if best[-1][1] is None and text:
            raise ValueError(f"No dictionary reading for {text!r}; add a lexicon entry or supply valid annotated readings")
        result = []
        end = len(text)
        while end:
            token = best[end][1]
            result.append(token)
            end = token["start"]
        result.reverse()
        if queries is None:
            for token in result:
                if token["length"] == 1 and token["text"] in self.character_fallback_readings:
                    token["query"] = self.character_fallback_readings[token["text"]]
        return result


def load_document(path: Path, lexicon: Lexicon) -> list[dict]:
    return load_document_with_name_positions(path, lexicon)[0]


def load_document_with_name_positions(path: Path, lexicon: Lexicon) -> tuple[list[dict], set[tuple[int, int]]]:
    """Load text or JSONL readings and map inline names to the original typing blocks."""
    source = path.read_text(encoding="utf-8-sig")
    if not source.strip():
        raise ValueError(f"Empty article: {path}")
    if path.suffix == ".jsonl":
        records = [json.loads(line) for line in source.splitlines() if line.strip()]
    else:
        records = [{"text": source}]
    result = []
    name_positions = set()
    for record_index, record in enumerate(records):
        text = record["text"]
        explicit = record.get("readings")
        location = f"{path}: record {record_index + 1}"
        if not isinstance(text, str) or (explicit is not None and (not isinstance(explicit, list) or len(explicit) != sum(han(c) for c in text))):
            raise ValueError(f"{location}: readings must match all Han characters")
        parts = name_marker_parts(text, location)
        reading_index = 0
        for part_index, part in enumerate(parts):
            is_name = part_index % 2 == 1
            if is_name and not all(map(han, part)):
                raise ValueError(f"{location}: expected a marked Chinese name, got {part!r}")
            for character in part:
                is_han = han(character)
                # A marker does not split a typing block or add literal keys.
                if result and result[-1]["record"] == record_index and result[-1]["han"] == is_han:
                    result[-1]["text"] += character
                else:
                    result.append({"text": character, "han": is_han, "record": record_index, "queries": []})
                if is_name:
                    name_positions.add((len(result) - 1, len(result[-1]["text"]) - 1))
                if is_han and explicit is not None:
                    result[-1]["queries"].append(query_for_reading(explicit[reading_index]))
                    reading_index += 1
    for block in result:
        if block["han"]:
            if not block["queries"]:
                tokens = lexicon.segment(block["text"])
                joined = "".join(token["query"] for token in tokens)
                block["queries"] = [joined[i:i + 2] for i in range(0, len(joined), 2)]
            block["tokens"] = lexicon.segment(block["text"], block["queries"])
    if not result or not any(block["text"].strip() for block in result):
        raise ValueError(f"Empty article: {path}")
    return result, name_positions
