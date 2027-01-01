"""Retained model rules; original Chui-Ping Cheng MIT code, modular Python port."""
from __future__ import annotations
from collections import defaultdict
class FrozenModel:
    """Read-only score reference for ordinary, unselected phonetic paths.

    This mirrors ordinary node choice and first-predecessor lookup. Numeric-unit
    bonuses and manual overrides are deliberately left to the native evaluator.
    """
    def __init__(self, db, aliases):
        self.words = defaultdict(list)
        self.transitions = defaultdict(dict)
        for q, word, p, b in db.execute('SELECT * FROM unigrams ORDER BY rowid'):
            self.words[q].append((word, p, b))
        for values in self.words.values():
            values.sort(key=lambda r: -r[1])
        for q, previous, word, p in db.execute('SELECT * FROM bigrams ORDER BY rowid'):
            current = self.transitions[q].get(previous)
            if current is None or p > current[1]:
                self.transitions[q][previous] = (word, p)
        unknown = self.words['*'][0]
        self.unknown = (unknown[1], unknown[2])
        for q, word in db.execute('SELECT key,value FROM "Mandarin-bpmf-cin" ORDER BY rowid'):
            values = self.words[q]
            if word not in {r[0] for r in values}:
                values.append((word, *self.unknown))
        self.aliases = aliases

    def word_score(self, query, word):
        return next((r[1] for r in self.words.get(query, ()) if r[0] == word), None)

    def best(self, query, previous, previous_query):
        values = self.words.get(query, ())
        top = values[0] if values else ('', *self.unknown)
        backoff = next((r[2] for r in self.words.get(previous_query, ()) if r[0] == previous), self.unknown[1])
        fallback = (top[0], top[1] + backoff)
        pair = self.transitions.get(previous_query + ' ' + query, {}).get(previous)
        return pair if pair is not None and pair[1] > fallback[1] else fallback

    def path(self, query):
        qs = [query[i:i+2] for i in range(0, len(query), 2)]
        n = len(qs)
        starts = [[] for _ in range(n)]
        ends = [[] for _ in range(n+1)]
        for start in range(n):
            for span in range(1, min(8, n-start)+1):
                q = ''.join(qs[start:start+span])
                queries = [q]
                if qs[start] in self.aliases:
                    queries.append(self.aliases[qs[start]] + ''.join(qs[start+1:start+span]))
                for item in queries:
                    if span > 1 and not self.words.get(item):
                        continue
                    starts[start].append((span, item))
                    ends[start+span].append((span, item))
        predecessors = ['!'] + [sorted(v, key=lambda x: (-x[0], x[1]))[0][1] if v else '' for v in ends[1:]]
        memo = {}
        def walk(at, previous):
            key = (at, previous)
            if key in memo:
                return memo[key]
            if at == n:
                _, score = self.best('$', previous, predecessors[at])
                return score, ()
            winner = None
            for span, q in starts[at]:
                word, score = self.best(q, previous, predecessors[at])
                rest, pieces = walk(at+span, word)
                trial = score + rest, ((word, span),) + pieces
                if winner is None or trial[0] > winner[0]:
                    winner = trial
            memo[key] = winner or (self.unknown[0], ())
            return memo[key]
        score, pieces = walk(0, '')
        return {'score': score, 'text': ''.join(w for w, _ in pieces),
                'spans': [span for _, span in pieces], 'pieces': [w for w, _ in pieces]}


    def forced_prefix_tail(self, query, prefix_query, prefix_word):
        """Score the unchanged ordinary tail after one new full Unigram.

        Its probability is omitted so the caller can solve a linear ceiling.
        The injected node is present only at offset zero; this is a conservative
        one-node comparison, not a replacement for native composition tests.
        """
        qs = [query[i:i+2] for i in range(0, len(query), 2)]
        n, consumed = len(qs), len(prefix_query)//2
        starts = [[] for _ in range(n)]
        ends = [[] for _ in range(n+1)]
        for start in range(n):
            for span in range(1, min(8, n-start)+1):
                q = ''.join(qs[start:start+span])
                queries = [q]
                if qs[start] in self.aliases:
                    queries.append(self.aliases[qs[start]] + ''.join(qs[start+1:start+span]))
                for item in queries:
                    if span > 1 and not self.words.get(item):
                        continue
                    starts[start].append((span, item))
                    ends[start+span].append((span, item))
        ends[consumed].append((consumed, prefix_query))
        predecessors = ['!'] + [sorted(v, key=lambda x: (-x[0], x[1]))[0][1] if v else '' for v in ends[1:]]
        memo = {}
        def chosen(q, previous, pq):
            if previous == prefix_word and pq == prefix_query:
                values = self.words.get(q, ())
                top = values[0] if values else ('', *self.unknown)
                pair = self.transitions.get(pq+' '+q, {}).get(previous)
                return pair if pair is not None and pair[1] > top[1] else (top[0], top[1])
            return self.best(q, previous, pq)
        def walk(at, previous):
            key = (at, previous)
            if key in memo:
                return memo[key]
            if at == n:
                return chosen('$', previous, predecessors[at])[1]
            best = None
            for span, q in starts[at]:
                word, score = chosen(q, previous, predecessors[at])
                trial = score + walk(at+span, word)
                if best is None or trial > best:
                    best = trial
            memo[key] = best if best is not None else self.unknown[0]
            return memo[key]
        return self.words['!'][0][2] + walk(consumed, prefix_word)
