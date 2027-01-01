"""Maximum-score lexical boundaries; original Chui-Ping Cheng MIT code."""
from dataclasses import dataclass
from pathlib import Path
import sqlite3,math,re
from .database import connect
HAN=re.compile(r'[\u3400-\u9fff]+').fullmatch
@dataclass(frozen=True)
class Token:
    start: int
    word: str
    query: str


class DatabaseLexicon:
    def __init__(self, path: Path, excluded_words: set[str]):
        self.words: dict[str, list[tuple[str, float]]] = {}
        with connect(path) as database:
            for query, word, probability in database.execute(
                "SELECT qstring,current,probability FROM unigrams ORDER BY rowid"
            ):
                if (word and word not in excluded_words and HAN(word)
                        and len(query) == 2 * len(word)):
                    self.words.setdefault(word, []).append((query, probability))
        self.max_length = max(map(len, self.words))

    def segment(self, text: str) -> list[Token]:
        best: list[tuple[float, Token | None]] = [(-math.inf, None)] * (len(text) + 1)
        best[0] = (0.0, None)
        for end in range(1, len(text) + 1):
            for start in range(max(0, end - self.max_length), end):
                for query, probability in self.words.get(text[start:end], ()):
                    score = best[start][0] + probability
                    if score > best[end][0]:
                        best[end] = (score, Token(start, text[start:end], query))
        if best[-1][1] is None:
            raise ValueError(f"cannot derive a local reading for {text}")
        result = []
        end = len(text)
        while end:
            token = best[end][1]
            assert token is not None
            result.append(token)
            end = token.start
        return result[::-1]
