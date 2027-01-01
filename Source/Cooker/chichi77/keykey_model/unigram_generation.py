#!/usr/bin/env python3
"""Generate typed lexical candidates into an explicitly isolated review directory.

Original tool, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
The generated scores are bounded estimates, never reported as observed counts.
No validation corpus is consulted and no production database is opened writable.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
try:
    import resource
except ImportError:
    resource=None
import re
import statistics
import shutil
import sqlite3
import sys

from .readings import query_for_reading
from .database import connect
from .calibration import calibrated_candidates
from .commonness import filter_common_unigrams


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)


def encode(row):
    return json.dumps([{'real': x.hex()} if isinstance(x, float) else x for x in row],
                      ensure_ascii=False, separators=(',', ':')).encode() + b'\n'


def table_hash(db, name, limit=None):
    h = hashlib.sha256()
    sql = 'SELECT rowid,* FROM "' + name.replace('"', '""') + '" ORDER BY rowid'
    if limit is not None:
        sql += f' LIMIT {int(limit)}'
    count = 0
    for row in db.execute(sql):
        h.update(encode(row))
        count += 1
    return {'rows': count, 'sha256': h.hexdigest()}


def json_write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def source_words(env):
    words, files = set(), []
    paths = env.source_word_paths
    for path in paths:
        files.append({'file': str(path), 'sha256': digest(path)})
        for line in path.read_text().splitlines():
            if not line or line.startswith('#'):
                continue
            word = line.split()[0]
            if word not in ('詞', 'word'):
                words.add(word)
    return words, files


def generate(env, base_path, output, rules_path):
    from types import SimpleNamespace
    args=SimpleNamespace(base=base_path,output=output,rules=rules_path,minimum_coverage=0)
    rules=json.loads(rules_path.read_text())
    if rules['schema']!=5:raise ValueError('Unsupported action rule schema')
    base_hash=digest(args.base)
    sources,source_identity=source_words(env)
    base=readonly(args.base)
    typeable = {q for q, word in base.execute('SELECT qstring,current FROM unigrams')
                if len(word) == 1 and len(q) == 2}
    typeable.update(q for q, word in base.execute('SELECT key,value FROM "Mandarin-bpmf-cin"')
                    if len(word) == 1 and len(q) == 2)
    unusable_readings = []
    lexicon = defaultdict(list)
    covered, pairs, model_words = set(sources), set(), set()
    existing_mass = defaultdict(float)
    for db in (base,):
        for q, word, probability, backoff in db.execute('SELECT * FROM unigrams'):
            covered.add(word)
            model_words.add(word)
            if db is base and word:
                if len(q) == len(word) * 2 and all(q[i:i+2] in typeable for i in range(0, len(q), 2)):
                    lexicon[word].append((q, probability, backoff))
                else:
                    unusable_readings.append({'word': word, 'qstring': q})
        for q, previous, current, probability in db.execute('SELECT * FROM bigrams'):
            if previous and current:
                covered.add(previous + current)
                pairs.add((previous, current))
            if db is base and previous:
                existing_mass[(q.split(' ')[0], previous)] += 10 ** probability
    for rows in lexicon.values():
        rows.sort(key=lambda r: (-r[1], r[0]))
    preferred = {word: rows[0] for word, rows in lexicon.items()}
    original_queries = defaultdict(list)
    for word, rows in lexicon.items():
        for q, p, _ in rows:
            original_queries[q].append((word, p))
    limits = rules['limits']
    classes, absent_objects = {}, {}
    for label, words in sorted(rules['classes'].items()):
        classes[label] = sorted(w for w in set(words) if w in preferred and
                                1 <= len(w) <= limits['object_characters'])
        absent_objects[label] = sorted(set(words) - set(classes[label]))
    manifest = {'unigram_total_count': env.unigram_total_count}
    unigram_score = math.log10(1 / manifest['unigram_total_count'])
    seen, unigrams, bigrams, unknown_roots, unknown_forms = set(), {}, {}, set(), set()
    duplicates, attempts = Counter(), Counter()
    admitted_controls = []

    def add_pair(root, left, right, category, rule):
        surface = left + right
        attempts[rule] += 1
        if left not in preferred or right not in preferred:
            raise ValueError('Pair endpoint missing from isolated lexicon')
        if not 2 <= len(surface) <= limits['combination_characters']:
            duplicates['length'] += 1
            return
        if (left, right) in bigrams:
            duplicates['duplicate_generated_pair'] += 1
            return
        ql, _, backoff = preferred[left]
        qr, probability, _ = preferred[right]
        if surface not in covered:
            seen.add(surface)
        bigrams[(left, right)] = {
            'kind': 'bigram', 'surface': surface, 'previous': left, 'current': right,
            'qstring': ql + ' ' + qr, 'root': root, 'class': category, 'rule': rule,
            'fallback_log10': probability + backoff,
        }

    for action in rules['actions']:
        root = action['root']
        if len(root) != 1:
            raise ValueError('Actions must be anchored to one existing Han character')
        if root not in preferred:
            unknown_roots.add(root)
            continue
        root_query = query_for_reading(action['reading']) if action.get('reading') else preferred[root][0]
        if root_query not in {r[0] for r in lexicon[root]}:
            raise ValueError(f'Reviewed root reading not found: {root}')
        for form in action['forms']:
            if not form.startswith(root):
                raise ValueError(f'Form {form} must start with root {root}')
            if form in preferred:
                choices = [r for r in lexicon[form] if r[0].startswith(root_query)]
                if not choices:
                    unknown_forms.add(form)
                    continue
                preferred[form] = choices[0]
            elif len(form) <= limits['unigram_characters']:
                suffix = form[len(root):]
                if suffix not in preferred or form in sources:
                    unknown_forms.add(form)
                    continue
                query = root_query + preferred[suffix][0]
                collisions = [(w, p) for w, p in original_queries.get(query, []) if w != form]
                score = unigram_score
                if collisions:
                    score = min(score - 2, min(p for _, p in collisions) - 2)
                preferred[form] = (query, score, 0.0)
                lexicon[form] = [preferred[form]]
                unigrams[form] = {
                    'kind': 'unigram', 'surface': form, 'previous': '', 'current': form,
                    'qstring': query, 'probability': score, 'root': root,
                    'class': 'action-form', 'rule': 'reviewed-action-form',
                    'homophones': sorted(w for w, _ in collisions),
                }
                if form not in covered:
                    seen.add(form)
            else:
                unknown_forms.add(form)
                continue
            for category in action['classes']:
                for obj in classes[category]:
                    add_pair(root, form, obj, category, 'typed-object')
        for complement in rules['complements']['aspect']:
            if complement in preferred:
                add_pair(root, root, complement, 'aspect', 'aspect')
        for complement in rules['complements'].get('direction_by_root', {}).get(root, []):
            if complement in preferred:
                add_pair(root, root, complement, 'direction', 'direction')
    for left, right in rules['negative_controls']:
        if (left, right) in bigrams:
            admitted_controls.append([left, right])
    if admitted_controls:
        raise ValueError(f'Type rules admitted negative controls: {admitted_controls}')
    unigrams, bigrams, allocation, calibration, pool_rows = calibrated_candidates(
        base, preferred, unigrams, bigrams, rules, sources, model_words, pairs,
        existing_mass, unigram_score, env)
    unigrams, pool_rows, commonness = filter_common_unigrams(unigrams, pool_rows, rules, args.base, env)
    allocation = [row for row in allocation if row['surface'] in unigrams]
    calibration['commonness_filter'] = commonness
    calibration['decision_counts'] = dict(Counter(row['status'] for row in pool_rows))
    if len(seen) < args.minimum_coverage:
        raise ValueError(f'Pool contains only {len(seen):,} distinct new combinations; minimum is {args.minimum_coverage:,}')
    output.mkdir(parents=True)
    entries = sorted([*unigrams.values(), *bigrams.values()], key=lambda r: (r['surface'], r['kind']))
    fields = ['kind', 'surface', 'previous', 'current', 'qstring', 'probability', 'root', 'class', 'rule', 'route', 'training_documents', 'commonness_basis']
    with (output / 'candidate-combinations.tsv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter='\t', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(entries)
    target = output / 'candidate.db'
    shutil.copyfile(args.base, target)
    with connect(target,env.log,write=True) as db:
        db.executemany('INSERT INTO unigrams VALUES(?,?,?,?)',
                       ((r['qstring'], r['current'], r['probability'], 0.0) for r in unigrams.values()))
        db.executemany('INSERT INTO bigrams VALUES(?,?,?,?)',
                       ((r['qstring'], r['previous'], r['current'], r['probability']) for r in bigrams.values()))
        db.commit()
        if db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise ValueError('Candidate SQLite integrity failed')
        preserved = {}
        for name, in base.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            old = table_hash(base, name)
            preserved[name] = table_hash(db, name, old['rows']) == old
        if not all(preserved.values()):
            raise ValueError('Existing base rows changed')
        counts = {name: db.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
                  for name in ('unigrams', 'bigrams')}
    samples = defaultdict(list)
    for row in sorted(entries, key=lambda r: hashlib.sha256(r['surface'].encode()).digest()):
        key = row['root']
        if len(samples[key]) < 8:
            samples[key].append(row)
    summary = {
        'role': 'isolated candidate for human review; not adopted',
        'coverage': len({r['surface'] for r in entries if r['surface'] not in covered}),
        'candidate_pool_new_coverage': len(seen),
        'candidate_pool_rows': len(pool_rows),
        'calibration': calibration,
        'unigram_additions': len(unigrams), 'bigram_additions': len(bigrams),
        'counts_after': counts, 'roots': sorted({r['root'] for r in entries}),
        'objects_per_class': {k: len(v) for k, v in classes.items()},
        'candidates_per_root': dict(Counter(r['root'] for r in entries)),
        'candidates_per_class': dict(Counter(r['class'] for r in entries)),
        'attempts': dict(attempts), 'exclusions': dict(duplicates),
        'unknown_roots': sorted(unknown_roots), 'unknown_forms': sorted(unknown_forms),
        'unusable_base_readings_excluded': unusable_readings,
        'unigram_new_coverage': sum(w not in covered for w in unigrams),
        'unigram_dependency_rows_already_covered': sum(w in covered for w in unigrams),
        'absent_objects': absent_objects, 'negative_controls_admitted': admitted_controls,
        'existing_tables_preserved': preserved, 'weight_policy': rules['weight_policy'],
        'new_unigram_log10': unigram_score,
        'weight_note': 'Only new Unigrams are inserted. Scores use existing merge gains, conservative document-evidence ceilings, existing-homophone protection and complete continuation-path ceilings. Existing Bigrams are unchanged. Document support is surface evidence, not tokenizer transition frequency.',
        'identity': {'base_sha256': base_hash, 'rules_sha256': digest(args.rules),
                     'generator_sha256': digest(Path(__file__)), 'sources': source_identity,
                     'candidate_sha256': digest(target), 'candidate_tsv_sha256': digest(output / 'candidate-combinations.tsv')},
        'generation_peak_rss_bytes': (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None),
        'candidate_bytes': target.stat().st_size, 'base_bytes': args.base.stat().st_size,
    }
    json_write(output / 'generation-summary.json', summary)
    json_write(output / 'score-allocation.json', allocation)
    json_write(output / 'calibration-evidence.json', calibration)
    json_write(output / 'commonness-review.json', commonness)
    pool_fields = ['surface','previous','current','qstring','root','class','rule','status','route',
                   'training_documents','baseline_text','baseline_score','left_preferred','right_preferred',
                   'proposed_log10','final_log10','continuation_ceiling','continuation_checks','standalone_winner','commonness_basis','commonness_reason','boundary_training_documents','semantic_families','semantic_guard']
    with (output / 'candidate-pool.tsv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=pool_fields, delimiter='\t', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(pool_rows)
    json_write(output / 'stratified-samples.json', dict(samples))
    base.close()
    return summary
