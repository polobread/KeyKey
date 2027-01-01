#!/usr/bin/env python3
"""Read-only reference selectors for retained isolated Bigram rules.

Original tool, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
No database is ever opened writable. Selection is not production adoption.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
STAGES = ('eos', 'whole', 'fallback', 'context', 'bos')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


class Row(NamedTuple):
    rowid: int
    query: str
    previous: str
    current: str
    probability: float

    @property
    def queries(self):
        return self.query.split(' ')


class Model:
    """An offline cooked-model snapshot; does not read a user/learning DB."""
    def __init__(self, database, policy):
        self.path = Path(database).resolve(strict=True)
        self.policy = policy
        self.numeric = set(policy['numeric_characters'])
        self.units = set(policy['unit_words'])
        self.unigrams, self.top = {}, {}
        with sqlite3.connect(self.path.as_uri() + '?mode=ro&immutable=1', uri=True) as db:
            db.execute('PRAGMA query_only=ON')
            for query, word, probability, backoff in db.execute(
                    'SELECT qstring,current,probability,backoff FROM unigrams '
                    'ORDER BY probability DESC,rowid'):
                if not isinstance(query, str) or not isinstance(word, str):
                    raise ValueError('Invalid Unigram text/key')
                probability, backoff = self.number(probability), self.number(backoff)
                if (query, word) in self.unigrams:
                    raise ValueError('Duplicate Unigram text/reading key')
                self.unigrams[query, word] = probability, backoff
                self.top.setdefault(query, (word, probability))
            self.rows = []
            for rowid, query, previous, current, probability in db.execute(
                    'SELECT rowid,qstring,previous,current,probability '
                    'FROM bigrams ORDER BY rowid'):
                if not all(isinstance(v, str) for v in (query, previous, current)):
                    raise ValueError('Invalid Bigram text/key')
                parts = query.split(' ')
                if len(parts) != 2 or not all(parts):
                    raise ValueError('Invalid Bigram reading boundary')
                if (parts[0], previous) not in self.unigrams or (parts[1], current) not in self.unigrams:
                    raise ValueError('Bigram endpoint lacks exact Unigram reading')
                self.rows.append(Row(rowid, query, previous, current, self.number(probability)))
        if ('*', '') not in self.unigrams:
            raise ValueError('Missing unknown Unigram/backoff')
        self.unknown = self.unigrams['*', '']
        self.unit_queries = {q for q, w in self.unigrams if w in self.units}
        self.groups = defaultdict(list)
        for row in self.rows:
            self.groups[row.query, row.previous].append(row)
        for values in self.groups.values():
            values.sort(key=lambda row: -row.probability)  # stable original rowid order
        self.heads = {key: values[0] for key, values in self.groups.items()}

    @staticmethod
    def number(value):
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError('Invalid model score')
        return float(value)

    def fallback(self, row):
        qa, qb = row.queries
        word, probability = self.top[qb]
        return word, probability + self.unigrams[qa, row.previous][1]

    def record(self, row, reason, **extra):
        word, fallback = self.fallback(row)
        head = self.heads[row.query, row.previous]
        return {'rowid': row.rowid, 'qstring': row.query, 'previous': row.previous,
                'current': row.current, 'probability': row.probability, 'reason': reason,
                'top_unigram': word, 'default_fallback': fallback,
                'conditional_head_rowid': head.rowid, 'conditional_head_word': head.current,
                'conditional_head_probability': head.probability, **extra}

    def ordinary_changes(self, selected):
        """Local Node::best only; it is not a whole-path or numeric-unit proof."""
        removed = {r['rowid'] for r in selected}
        changed = 0
        for values in self.groups.values():
            before = values[0]
            after = next((r for r in values if r.rowid not in removed), None)
            fallback = self.fallback(before)
            old = (before.current, before.probability) if before.probability > fallback[1] else fallback
            new = (after.current, after.probability) if after and after.probability > fallback[1] else fallback
            changed += (old[0], old[1].hex()) != (new[0], new[1].hex())
        return changed


def select_rows(model, stage):
    if stage not in STAGES:
        raise ValueError('Unknown selection stage')
    if stage == 'eos':
        eos = [(q, w, *scores) for (q, w), scores in model.unigrams.items() if q == '$']
        if eos != [('$', '', 0.0, 0.0)]:
            raise ValueError('Historical EOS profile requires one empty zero-score EOS Unigram')
    active = set()
    if stage in ('fallback', 'context'):
        candidates = model.rows if stage == 'fallback' else model.heads.values()
        active = {(r.previous, r.current) for r in candidates
                  if r.probability > model.fallback(r)[1]}
    if stage == 'whole':
        return select_whole(model)
    selected = []
    for row in model.rows:
        qa, qb = row.queries
        a, b, probability = row.previous, row.current, row.probability
        fallback = model.fallback(row)[1]
        head = model.heads[row.query, a]
        reason = None
        if stage == 'eos':
            if (a and not b and qb == '$' and probability <= fallback
                    and probability <= model.unigrams['$', ''][0] + model.unknown[1]):
                reason = 'eos-fallback-dominated'
        elif stage == 'bos':
            if qa == '!' and not a and b and not any(c in model.numeric for c in b):
                if probability <= fallback:
                    reason = 'bos-default-fallback-dominated'
                elif probability < head.probability:
                    reason = 'bos-strictly-weaker-conditional'
        elif a and b and not any(c in model.numeric for c in a + b) and (a, b) in active:
            if stage == 'fallback':
                if qa not in model.unit_queries and qb not in model.unit_queries and probability <= fallback:
                    reason = 'default-fallback-dominated-reading'
            elif probability <= fallback:
                reason = 'default-fallback-dominated-reading'
            elif probability < head.probability:
                reason = 'strictly-weaker-conditional-reading'
        if reason:
            selected.append(model.record(row, reason))
    return selected


def select_whole(model):
    """Retained stage-14 screen, not the stricter stage-17 follow-up audit."""
    incoming = defaultdict(lambda: -math.inf)
    incoming_conflicts, outgoing_conflicts = set(), set()
    for row in model.rows:  # deliberately all rows, not only conditional heads
        qa, qb = row.queries
        bo = model.unigrams[qa, row.previous][1]
        key = qb, row.current
        incoming[key] = max(incoming[key], row.probability - bo)
        if row.current != model.top[qb][0] and row.probability > model.fallback(row)[1]:
            incoming_conflicts.add(qb)
            outgoing_conflicts.add((qa, row.previous))
    selected = []
    for row in model.rows:
        qa, qb = row.queries
        a, b = row.previous, row.current
        word, query = a + b, qa + qb
        if not a or not b or (query, word) not in model.unigrams:
            continue
        if any(c in model.numeric for c in word):
            continue
        if any(q in model.unit_queries for q in (qa, qb, query)):
            continue
        if model.top[query][0] != word or model.top[qb][0] != b:
            continue
        if query in incoming_conflicts or (query, word) in outgoing_conflicts:
            continue
        if model.heads[row.query, a].rowid != row.rowid:
            continue
        fallback = model.fallback(row)[1]
        other = max((r.probability for r in model.groups[row.query, a]
                     if r.rowid != row.rowid), default=-math.inf)
        if other > fallback:
            continue
        pa = model.unigrams[qa, a][0]
        pw, bw = model.unigrams[query, word]
        margin = (pw - max(pa, incoming[qa, a]) - max(row.probability, fallback)
                  + min(bw, model.unknown[1]))
        if margin >= 0:
            selected.append(model.record(row, 'historical-whole-unigram-screen', envelope_margin=margin))
    return selected


def audit_whole_context(model):
    """Stage-17 follow-up; reports evidence, never an additional delete stage."""
    incoming = defaultdict(lambda: -math.inf)
    incoming_bad = set()
    outgoing_bad = defaultdict(set)
    outgoing_gain = defaultdict(lambda: -math.inf)
    for row in model.heads.values():
        qa, qb = row.queries
        bo = model.unigrams[qa, row.previous][1]
        fallback = model.fallback(row)[1]
        if row.probability > fallback:
            incoming[qb, row.current] = max(incoming[qb, row.current], row.probability - bo)
        outgoing_gain[row.previous] = max(outgoing_gain[row.previous],
            row.probability - model.top[qb][1], bo, model.unknown[1])
        if row.current != model.top[qb][0] and row.probability > fallback:
            incoming_bad.add(qb)
            outgoing_bad[row.previous].add(row.rowid)
    result = []
    for row in model.rows:
        qa, qb = row.queries
        a, b, word, query = row.previous, row.current, row.previous + row.current, qa + qb
        if not a or not b or (query, word) not in model.unigrams:
            continue
        pa = model.unigrams[qa, a][0]
        pw, bw = model.unigrams[query, word]
        fallback = model.fallback(row)[1]
        reasons = []
        if any(c in model.numeric for c in word): reasons.append('numeric-text')
        if any(q in model.unit_queries for q in (qa, qb, query)): reasons.append('unit-query')
        if model.top[query][0] != word: reasons.append('whole-not-top')
        if model.top[qb][0] != b: reasons.append('right-not-top')
        if query in incoming_bad: reasons.append('incoming-whole-conflict')
        if outgoing_bad[word]: reasons.append('outgoing-whole-conflict')
        if model.heads[row.query, a].rowid != row.rowid: reasons.append('not-conditional-head')
        if max((r.probability for r in model.groups[row.query, a] if r.rowid != row.rowid),
               default=-math.inf) > fallback: reasons.append('reveal-competitor')
        margin = pw - max(pa, incoming[qa, a]) - max(row.probability, fallback) + min(bw, model.unknown[1])
        gain = max(model.unigrams[qb, b][1], model.unknown[1], outgoing_gain[b])
        loose = not reasons and margin >= 0
        if margin < 0: reasons.append('local-envelope')
        if outgoing_bad[b]: reasons.append('right-token-can-change-next-word')
        if margin - gain < 0: reasons.append('right-token-outgoing-uplift-budget')
        result.append({'rowid': row.rowid, 'qstring': row.query, 'previous': a, 'current': b,
                       'whole': word, 'local_envelope_margin': margin,
                       'right_token_maximum_outgoing_uplift': gain, 'stricter_margin': margin - gain,
                       'loose_screen_passed': loose, 'passes_stricter_screen': not reasons,
                       'decision': 'review-only', 'reasons': ';'.join(reasons)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--stage', choices=(*STAGES, 'whole-audit'), required=True)
    parser.add_argument('--policy', type=Path, default=HERE / 'bigram-pruning-policy.json')
    parser.add_argument('--output', type=Path, required=True, help='new report directory; never a DB path')
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('Output already exists; use a new report directory')
    policy = json.loads(args.policy.read_text())
    if policy.get('schema') != 1 or policy.get('profile') != 'retained-isolated-v1':
        raise ValueError('Unsupported rule profile')
    before = digest(args.database)
    model = Model(args.database, policy)
    audit = args.stage == 'whole-audit'
    rows = audit_whole_context(model) if audit else select_rows(model, args.stage)
    changed = None if audit else model.ordinary_changes(rows)
    if args.stage in ('eos', 'fallback', 'context', 'bos') and changed:
        raise ValueError('Unexpected ordinary-node score/output change')
    if digest(args.database) != before:
        raise ValueError('Input DB changed during read-only analysis')
    args.output.mkdir(parents=True, exist_ok=False)
    fields = list(rows[0]) if rows else ['rowid', 'reason']
    with (args.output / ('review.tsv' if audit else 'selected.tsv')).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter='\t')
        writer.writeheader()
        writer.writerows(rows)
    summary = {'stage': args.stage, 'profile': policy['profile'], 'input_sha256': before,
        'input_unigrams': len(model.unigrams), 'input_bigrams': len(model.rows),
        'selected_rows': 0 if audit else len(rows), 'review_rows': len(rows) if audit else 0,
        'ordinary_local_state_changes': changed, 'database_modified': False,
        'policy_sha256': digest(args.policy), 'selector_sha256': digest(Path(__file__)),
        'status': 'read-only plan; requires isolated application and complete validation; not adopted'}
    if audit:
        summary.update(loose_screen_rows=sum(r['loose_screen_passed'] for r in rows),
                       stricter_screen_rows=sum(r['passes_stricter_screen'] for r in rows))
    (args.output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
