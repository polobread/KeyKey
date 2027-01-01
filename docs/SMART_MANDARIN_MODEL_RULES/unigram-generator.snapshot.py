#!/usr/bin/env python3
"""Generate typed lexical candidates into an explicitly isolated review directory.

Original tool, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
The generated scores are bounded estimates, never reported as observed counts.
No validation corpus is consulted and no production database is opened writable.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import resource
import re
import statistics
import shutil
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COOKER = ROOT / 'Source/Distributions/Takao/DatabaseCooker'
sys.path.insert(0, str(COOKER))
from phrase_unigram_supplement import query_for_reading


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


def source_words():
    words, files = set(), []
    paths = sorted((ROOT / 'DataSource/chichi77Collection').glob('phrase.*.tsv'))
    paths += [ROOT / 'DataSource/McBopomofo/phrase.occ',
              HERE / 'common-phrase-unigram.tsv', HERE / 'common-unigram-supplement.tsv',
              HERE / 'search-trend-unigram-source.txt']
    for path in paths:
        files.append({'file': str(path.relative_to(ROOT)), 'sha256': digest(path)})
        for line in path.read_text().splitlines():
            if not line or line.startswith('#'):
                continue
            word = line.split()[0]
            if word not in ('詞', 'word'):
                words.add(word)
    return words, files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--rules', type=Path, default=HERE / 'action-combination-rules.json')
    parser.add_argument('--minimum-coverage', type=int, default=200000)
    args = parser.parse_args()
    formal = ROOT / 'Source/Distributions/Takao/CookedDatabase/KeyKey.db'
    output = args.output.resolve()
    if 'Installer/local-builds' not in output.as_posix() or output.exists():
        raise ValueError('Output must be a new directory under Installer/local-builds')
    if args.base.resolve() == formal.resolve():
        raise ValueError('Use the verified PR 178 isolated candidate as the base')
    rules = json.loads(args.rules.read_text())
    if rules['schema'] != 5:
        raise ValueError('Unsupported rules schema')
    formal_hash, base_hash = digest(formal), digest(args.base)
    metadata = json.loads((HERE / 'review/gpt-cut-isolated/inputs.json').read_text())
    sources, source_identity = source_words()
    base, production = readonly(args.base), readonly(formal)
    for name in ('unigrams', 'bigrams'):
        actual = table_hash(base, name)
        if actual != metadata['approved_snapshot']['tables'][name]:
            raise ValueError(f'Base {name} differs from the PR 178 approved snapshot')
    typeable = {q for q, word in base.execute('SELECT qstring,current FROM unigrams')
                if len(word) == 1 and len(q) == 2}
    typeable.update(q for q, word in base.execute('SELECT key,value FROM "Mandarin-bpmf-cin"')
                    if len(word) == 1 and len(q) == 2)
    unusable_readings = []
    lexicon = defaultdict(list)
    covered, pairs, model_words = set(sources), set(), set()
    existing_mass = defaultdict(float)
    for db in (base, production):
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
    manifest = json.loads((HERE / 'smart-mandarin-model-manifest.json').read_text())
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
        existing_mass, unigram_score)
    unigrams, pool_rows, commonness = filter_common_unigrams(unigrams, pool_rows, rules, args.base)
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
    with sqlite3.connect(target) as db:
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
        'identity': {'base_sha256': base_hash, 'formal_sha256_before': formal_hash,
                     'formal_sha256_after': digest(formal), 'rules_sha256': digest(args.rules),
                     'generator_sha256': digest(Path(__file__)), 'sources': source_identity,
                     'candidate_sha256': digest(target), 'candidate_tsv_sha256': digest(output / 'candidate-combinations.tsv')},
        'generation_peak_rss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'candidate_bytes': target.stat().st_size, 'base_bytes': args.base.stat().st_size,
    }
    if summary['identity']['formal_sha256_after'] != formal_hash:
        raise ValueError('Formal database changed during experiment')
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
    print(json.dumps({k: summary[k] for k in ('coverage', 'unigram_additions', 'bigram_additions', 'counts_after', 'unknown_roots')}, ensure_ascii=False), flush=True)


class FrozenModel:
    """Read-only score reference for ordinary, unselected phonetic paths.

    This mirrors ordinary node choice and first-predecessor lookup. Numeric-unit
    bonuses and manual overrides are deliberately left to the native evaluator.
    """
    def __init__(self, db):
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
        self.aliases = {}
        source = (ROOT / 'Source/Guanyinma/src/walker.rs').read_text()
        alias_body = source.split('fn reading_alias(', 1)[1].split('\n}', 1)[0]
        for line in alias_body.splitlines():
            if '=> Some(' not in line:
                continue
            left, right = line.split('=> Some(', 1)
            target = json.loads(right.split(')', 1)[0])
            for literal in re.findall(r'"(?:[^"\\]|\\.)*"', left):
                self.aliases[json.loads(literal)] = target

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


def training_support(pool, extra_words):
    """Count typed surface evidence by document; never call it token counts."""
    frames = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for row in pool.values():
        right = row['current']
        frames[row['root']][row['previous']][right[0]].add(right)
    matcher = re.compile('[' + re.escape(''.join(sorted(frames))) + ']')
    counts, extra_counts = Counter(), Counter()
    lengths = sorted({len(w) for w in extra_words})
    sources = []
    for version in (2, 3, 4):
        path = ROOT / f'DataSource/AISyntheticArticles/typing-articles-v{version}.jsonl'
        articles = 0
        for line in path.read_text().splitlines():
            record = json.loads(line)
            text = re.sub(r'〖[^〗]*〗|⟦[^⟧]*⟧', '\n', record['text'])
            found = set()
            for match in matcher.finditer(text):
                at = match.start()
                for left, initials in frames[match.group()].items():
                    if not text.startswith(left, at):
                        continue
                    boundary = at + len(left)
                    if boundary >= len(text):
                        continue
                    for right in initials.get(text[boundary], ()):
                        if text.startswith(right, boundary):
                            found.add((left, right))
            counts.update(found)
            # Count exact lexical strings once per document. Inline names were
            # already replaced by newlines and never bridge a training edge.
            extra_found = set()
            for at, char in enumerate(text):
                if not ('\u3400' <= char <= '\u9fff'):
                    continue
                for size in lengths:
                    word = text[at:at+size]
                    if word in extra_words:
                        extra_found.add(word)
            extra_counts.update(extra_found)
            articles += 1
        sources.append({'file': str(path.relative_to(ROOT)), 'articles': articles, 'sha256': digest(path)})
    if sum(s['articles'] for s in sources) != 2300:
        raise ValueError('Calibration requires the original 2,300 training articles')
    return counts, sources, extra_counts


def calibrated_candidates(base, preferred, new_forms, pool, rules, source_words_set,
                          model_words, existing_pairs, existing_mass, count_one):
    config = rules['calibration']
    if config['new_bigram_rows'] != 0:
        raise ValueError('This experiment only permits new Unigrams')
    reference = FrozenModel(base)
    roots = {form: a['root'] for a in rules['actions'] for form in a['forms']}
    form_gains, compound_gains = [], []
    for form, root in roots.items():
        suffix = form[len(root):]
        if form == root or root not in preferred or suffix not in preferred or form not in preferred:
            continue
        rq, rp, rb = preferred[root]
        sq, sp, _ = preferred[suffix]
        current = reference.word_score(rq+sq, form)
        if current is not None:
            form_gains.append(current-rp-sp-rb)
    for row in pool.values():
        left, right = row['previous'], row['current']
        ql, qr = row['qstring'].split(' ')
        complete = reference.word_score(ql+qr, left+right)
        if complete is not None and row['rule'] == 'typed-object':
            compound_gains.append(complete-preferred[left][1]-preferred[right][1]-preferred[left][2])
    def estimate(values, policy):
        positive = sorted(x for x in values if x > 0)
        if not positive:
            raise ValueError('No existing calibration evidence')
        raw = statistics.median(positive)
        value = max(policy['minimum'], min(policy['maximum'], raw))
        return value, {'samples':len(values), 'positive_samples':len(positive),
                       'positive_median':raw, 'chosen_log10_bonus':value}
    form_bonus, form_evidence = estimate(form_gains, config['form_bonus'])
    compound_bonus, compound_evidence = estimate(compound_gains, config['compound_bonus'])
    lexical_words = {w for values in reference.words.values() for w,p,b in values
                     if 2 <= len(w) <= config['full_unigram_maximum_characters']}
    support, training_sources, lexical_support = training_support(pool, lexical_words | set(new_forms))
    # Only attested lexical continuations protect a path; enumerated validation
    # sentences and article errors are never read by the generator.
    continuations = defaultdict(list)
    for q, values in reference.words.items():
        for word, probability, backoff in values:
            if (len(q) != 2*len(word) or len(word) < 2 or
                lexical_support[word] < config['continuation_minimum_documents']):
                continue
            for end in range(1, len(word)):
                continuations[q[:2*end]].append((q, word))
    for q in continuations:
        continuations[q] = sorted(set(continuations[q]))
    collision_cap = {}
    def protect(query, word, score):
        old = [p for w,p,b in reference.words.get(query, ()) if w != word]
        if old:
            ceiling = min(old)-config['existing_homophone_log10_gap']
            collision_cap[word] = ceiling
            return min(score, ceiling)
        return score
    def confidence_ceiling(documents):
        equivalent_count = min(config['maximum_new_unigram_equivalent_count'],
                               config['unattested_equivalent_count']*(1+documents))
        return count_one + math.log10(equivalent_count)
    unigrams = {}
    for form,row in sorted(new_forms.items()):
        root = row['root']; suffix = form[len(root):]
        documents = lexical_support[form]
        rp,rb = preferred[root][1:];sp = preferred[suffix][1]
        score = protect(row['qstring'],form,min(confidence_ceiling(documents),rp+sp+rb+form_bonus))
        row.update(probability=score,route='action-form-dependency',training_documents=documents)
        unigrams[form] = row
        preferred[form] = (row['qstring'],score,0.0)
    def semantic_component(left, root):
        own = preferred[left][1];suffix = left[len(root):]
        if left != root and suffix in preferred:
            rp,rb = preferred[root][1:];sp = preferred[suffix][1]
            return max(own,rp+sp+rb+form_bonus)
        return own
    margin = config['minimum_path_log10_margin']
    decisions, guards = Counter(), []
    def continuation_limit(ql,qr,left,right,query,surface):
        ceiling=float('inf');checked=0;strongest=None
        # Compare whole equal-reading strings where an attested longer word
        # starts at this semantic boundary and has a different prefix.
        for cq,word in continuations.get(qr,()):
            if word.startswith(right):
                continue
            context = ql+cq
            if len(context)//2>config['continuation_window_syllables']:
                continue
            original = reference.path(context)
            if original['text'][len(left):len(left)+len(word)] != word:
                continue
            tail = reference.forced_prefix_tail(context,query,surface)
            limit = original['score']-tail-margin
            checked+=1
            if limit<ceiling:
                ceiling=limit;strongest={'word':word,'query':context,
                    'baseline_text':original['text'],'baseline_log10':original['score'],
                    'forced_tail_log10':tail,'ceiling_log10':limit,
                    'training_documents':lexical_support[word]}
        return ceiling,checked,strongest
    raw_scores={w:r['probability'] for w,r in unigrams.items()}
    word_ceilings={}
    for form,entry in sorted(unigrams.items()):
        root=entry['root'];suffix=form[len(root):]
        query=entry['qstring'];ql=query[:2*len(root)];qr=query[2*len(root):]
        ceiling,checked,strongest=continuation_limit(ql,qr,root,suffix,query,form)
        word_ceilings[form]=ceiling
        proposed=entry['probability'];entry['probability']=min(proposed,ceiling)
        preferred[form]=(query,entry['probability'],0.0)
        if checked:
            guards.append({'surface':form,'qstring':query,'proposed_log10':proposed,
                'final_log10':entry['probability'],'checked_continuations':checked,
                'ceiling_applied':entry['probability']<proposed,'strongest':strongest,
                'role':'action-form-dependency'})
    for index,row in enumerate(pool.values(),1):
        left,right = row['previous'],row['current'];surface=row['surface']
        ql,qr = row['qstring'].split(' ');query=ql+qr
        baseline = reference.path(query)
        documents = support[(left,right)]
        row.update(baseline_text=baseline['text'],baseline_score=baseline['score'],
                   training_documents=documents,
                   left_preferred=reference.best(ql,'','!')[0]==left if ql in reference.words else True,
                   right_preferred=bool(reference.words.get(qr) and reference.words[qr][0][0]==right))
        if surface in model_words or surface in source_words_set:
            row['status']='existing-word-preserved'
        elif len(surface)>config['full_unigram_maximum_characters']:
            row['status']='inactive-length'
        else:
            bonus = compound_bonus if row['rule']=='typed-object' else form_bonus
            proposed = semantic_component(left,row['root'])+preferred[right][1]+preferred[left][2]+bonus
            proposed = protect(query,surface,min(confidence_ceiling(documents),proposed))
            ceiling,checked,strongest=continuation_limit(ql,qr,left,right,query,surface)
            score=min(proposed,ceiling)
            entry={'kind':'unigram','surface':surface,'previous':'','current':surface,
                   'qstring':query,'probability':score,'root':row['root'],'class':row['class'],
                   'rule':row['rule'],'route':'unigram-only', 'training_documents':documents}
            # Different valid word boundaries may describe the same new word.
            # Keep the strongest constituent estimate but every applicable ceiling.
            raw_scores[surface]=max(raw_scores.get(surface,float('-inf')),proposed)
            word_ceilings[surface]=min(word_ceilings.get(surface,float('inf')),ceiling)
            entry['probability']=min(raw_scores[surface],word_ceilings[surface])
            unigrams[surface]=entry
            standalone = score+reference.forced_prefix_tail(query,query,surface)>baseline['score']
            row.update(status='active-unigram',route='unigram-only',proposed_log10=proposed,
                       final_log10=score,continuation_ceiling=ceiling if math.isfinite(ceiling) else '',
                       continuation_checks=checked,standalone_winner=standalone)
            if checked:
                guards.append({'surface':surface,'qstring':query,'proposed_log10':proposed,
                    'final_log10':score,'checked_continuations':checked,
                    'ceiling_applied':score<proposed,'strongest':strongest})
        decisions[row['status']]+=1
        if index%10000==0:
            print(f'unigram routing: {index}/{len(pool)}',flush=True)
    # Every boundary sharing a surface sees the final aggregate score. No later
    # decomposition can undo a ceiling established by an earlier decomposition.
    for row in pool.values():
        if row['status']=='active-unigram':
            row['final_log10']=unigrams[row['surface']]['probability']
    for word,ceiling in word_ceilings.items():
        assert unigrams[word]['probability'] <= ceiling
    evidence={'compound':compound_evidence,'action_form':form_evidence,
              'training_sources':training_sources,'supported_pairs':len(support),
              'attested_lexical_strings':len(lexical_support),
              'decision_counts':dict(decisions),'protected_new_homophones':collision_cap,
              'continuation_guard_rows':len(guards),
              'continuation_ceilings_applied':sum(r['ceiling_applied'] for r in guards),
              'new_bigram_rows':0,'policy':config,
              'score_reference_note':'Frozen ordinary paths with one injected-prefix comparison. Actual native replay, composition boundaries and complete corpus results remain decisive.'}
    return unigrams,{},guards,evidence,list(pool.values())



def boundary_training_support(rows, base_path):
    """Reuse the existing base segmenter to reject prefix/suffix fragments."""
    pairs=defaultdict(list)
    for row in rows:
        pair=(row['previous'],row['current'])
        if pair not in pairs[row['surface']]:pairs[row['surface']].append(pair)
    if not pairs:
        return Counter(),{'tested_pairs':0,'sources':[]}
    spec=importlib.util.spec_from_file_location('commonness_base_segmenter',HERE/'build-search-trend-unigram.py')
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    lexicon=module.DatabaseLexicon(base_path,set())
    sizes=sorted({len(word) for word in pairs});initials={word[0] for word in pairs}
    counts=Counter();sources=[];failed_runs=0
    for version in (2,3,4):
        path=ROOT/f'DataSource/AISyntheticArticles/typing-articles-v{version}.jsonl';articles=0
        for line in path.read_text().splitlines():
            record=json.loads(line);text=re.sub(r'〖[^〗]*〗|⟦[^⟧]*⟧','\n',record['text']);found=set()
            for run_match in re.finditer(r'[\u3400-\u9fff]+',text):
                run=run_match.group();matches=[]
                for start,char in enumerate(run):
                    if char not in initials:continue
                    for size in sizes:
                        word=run[start:start+size]
                        if word in pairs:matches.append((start,word))
                if not matches:continue
                try:tokens=lexicon.segment(run)
                except ValueError:
                    failed_runs+=1;continue
                boundaries={0,len(run)}
                for token in tokens:boundaries.add(token.start);boundaries.add(token.start+len(token.word))
                for start,word in matches:
                    end=start+len(word)
                    if start not in boundaries or end not in boundaries:continue
                    for left,right in pairs[word]:
                        if start+len(left) in boundaries:found.add((left,right))
            counts.update(found);articles+=1
        sources.append({'file':str(path.relative_to(ROOT)),'articles':articles,'sha256':digest(path)})
    return counts,{'tested_pairs':sum(len(v) for v in pairs.values()),'supported_pairs':len(counts),
        'failed_runs_skipped':failed_runs,'sources':sources,
        'segmenter_sha256':digest(HERE/'build-search-trend-unigram.py'),
        'base_sha256':digest(base_path),'support_counts':[{'previous':a,'current':b,'documents':n} for (a,b),n in sorted(counts.items())]}


def filter_common_unigrams(unigrams, pool_rows, rules, base_path):
    """Admission based on ordinary usage, never a retained percentage.

    This only removes generated rows. It does not change an accepted score,
    invent a missing pool combination, or consult validation articles.
    """
    policy = rules['commonness_filter']
    common_roots = {frame['root'] for frame in policy['everyday_frames']}
    common_objects = {word for frame in policy['everyday_frames'] for word in frame['objects']}
    typical_pairs = {(form,word) for frame in policy['everyday_frames']
                     for form in frame['forms'] for word in frame['objects']}
    explicit_forms = {form for frame in policy['everyday_frames'] for form in frame['forms']}
    bare_forms = explicit_forms | set(policy['ordinary_bare_forms'])
    aspect_roots = set(policy['ordinary_aspect_roots'])
    directions = policy['ordinary_directions']
    family_policy=policy['semantic_expansion']
    compiled={}
    for name,definition in family_policy['families'].items():
        members=set(definition.get('words',()))
        for source_class in definition.get('classes',()):members.update(rules['classes'][source_class])
        if definition.get('pattern'):members={w for w in members if re.fullmatch(definition['pattern'],w)}
        members.difference_update(definition.get('exclude',()))
        compiled[name]=members
    for name,definition in family_policy['families'].items():
        # Derived types reference base types only, making inheritance explicit and
        # independent of JSON ordering; no whole-phrase exclusion list is used.
        for source in tuple(definition.get('source_families',()))+tuple(definition.get('exclude_families',())):
            if (family_policy['families'][source].get('source_families') or
                family_policy['families'][source].get('exclude_families')):
                raise ValueError('Derived semantic types must reference base types')
        for source in definition.get('source_families',()):compiled[name].update(compiled[source])
        for source in definition.get('exclude_families',()):compiled[name].difference_update(compiled[source])
    noun_families=defaultdict(set)
    for name,members in compiled.items():
        for word in members:noun_families[word].add(name)
    operator_families=defaultdict(set)
    operator_minimum={}
    for relation in family_policy['relations']:
        minimum=relation.get('minimum_boundary_documents',0)
        for form in relation['forms']:
            operator_families[form].update(relation['families'])
            for family in relation['families']:
                key=(form,family)
                operator_minimum[key]=min(operator_minimum.get(key,minimum),minimum)
    needed=[row for row in pool_rows if row['status']=='active-unigram' and int(row['training_documents'])>0]
    bounded_support, boundary_evidence = boundary_training_support(needed, base_path)
    accepted_reasons = defaultdict(set)
    for row in pool_rows:
        if row['status'] != 'active-unigram':
            continue
        word,root = row['surface'],row['root']
        if (row['previous'],row['current']) in typical_pairs:
            accepted_reasons[word].add('reviewed-everyday-frame')
        if row['rule']=='aspect' and root in aspect_roots:
            accepted_reasons[word].add('ordinary-productive-aspect')
        if row['rule']=='direction' and row['current'] in directions.get(root,()):
            accepted_reasons[word].add('ordinary-productive-direction')
        if word in bare_forms:
            accepted_reasons[word].add('reviewed-ordinary-bare-form')
        row['boundary_training_documents'] = bounded_support[(row['previous'],row['current'])]
        if (row['boundary_training_documents'] >= policy['cross_document_minimum'] and
            root in common_roots and row['current'] in common_objects):
            accepted_reasons[word].add('repeated-complete-boundaries-and-everyday-vocabulary')
        semantic_hits={name for name in noun_families[row['current']] & operator_families[row['previous']]
                       if row['boundary_training_documents']>=operator_minimum[(row['previous'],name)]}
        row['semantic_families']=';'.join(sorted(semantic_hits))
        if semantic_hits:
            if len(word)==2 and row['boundary_training_documents']<family_policy['new_two_character_minimum_boundary_documents']:
                row['semantic_guard']='new-two-character-pair-needs-repeated-complete-boundaries'
            elif (row['previous']!=root and row['previous'] not in family_policy['ordinary_extended_forms'] and
                  row['boundary_training_documents']<family_policy['new_extended_form_minimum_boundary_documents']):
                row['semantic_guard']='extended-form-needs-repeated-complete-boundaries'
            else:
                accepted_reasons[word].update('everyday-semantic-family:'+name for name in semantic_hits)

    # Standalone action-form dependencies use the same everyday-root boundary.
    for word,row in unigrams.items():
        root=row['root']
        if (row['rule']=='reviewed-action-form' and root in common_roots and
            word in bare_forms):
            accepted_reasons[word].add('ordinary-standalone-action-form')
    kept={};decisions=[];reasons=Counter()
    for word,row in unigrams.items():
        evidence=sorted(accepted_reasons[word])
        if evidence:
            kept[word]=row.copy();kept[word]['commonness_basis']=';'.join(evidence)
            decision='retained';reason=';'.join(evidence)
        else:
            decision='excluded';reason='not-an-everyday-frame-and-insufficient-repeated-everyday-use'
        reasons[decision]+=1
        decisions.append({'surface':word,'qstring':row['qstring'],'root':row['root'],
                          'probability':row['probability'],'training_documents':row.get('training_documents',0),
                          'decision':decision,'reason':reason})
    for row in pool_rows:
        if row['status']=='active-unigram':
            if row['surface'] in kept:
                row['commonness_basis']=kept[row['surface']]['commonness_basis']
                row['commonness_reason']='retained as everyday usage'
            else:
                row['status']='excluded-low-commonness'
                row['commonness_basis']=''
                row['commonness_reason']='not an everyday frame and insufficient repeated everyday use'
    report={'role':policy['role'],'before':len(unigrams),'retained':len(kept),
            'excluded':len(unigrams)-len(kept),'counts':dict(reasons),'scores_unchanged':True,
            'new_bigram_rows':0,'policy':policy,'compiled_semantic_families':{k:sorted(v) for k,v in compiled.items()},'boundary_training_evidence':boundary_evidence,'decisions':decisions}
    assert all(kept[word]['probability']==unigrams[word]['probability'] for word in kept)
    return kept,pool_rows,report


if __name__ == '__main__':
    main()
