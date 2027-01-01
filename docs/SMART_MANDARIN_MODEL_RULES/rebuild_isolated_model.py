#!/usr/bin/env python3
"""Reproduce the retained AI-segmented isolated model from rules, not old row lists.

Original tool, Copyright (c) 2027 Chui-Ping Cheng. MIT License.
Only the frozen, reviewed input profile is accepted. Production is never written.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import csv
import gc
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from select_bigram_rows import Model, audit_whole_context, digest, select_rows

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[1]
LOCAL_BUILDS = REPOSITORY / 'Installer/local-builds'
FORMAL = REPOSITORY / 'Source/Distributions/Takao/CookedDatabase/KeyKey.db'

# Load the archived code in a child process. Its source/cooker dependencies come
# from the verified checkout, while __file__ still hashes the archived generator.
# No file is installed into or changed within the source checkout.
UNIGRAM_CHILD = r"""
import importlib.util
from pathlib import Path
import sys
snapshot, source, base, output, rules = map(Path, sys.argv[1:])
cooker = source / 'Source/Distributions/Takao/DatabaseCooker'
sys.path.insert(0, str(cooker))
helper_spec = importlib.util.spec_from_file_location(
    'phrase_unigram_supplement', cooker / 'phrase_unigram_supplement.py')
helper = importlib.util.module_from_spec(helper_spec)
sys.modules[helper_spec.name] = helper
helper_spec.loader.exec_module(helper)
spec = importlib.util.spec_from_file_location('preserved_unigram_rules', snapshot)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
module.ROOT, module.HERE, module.COOKER = source, source / 'DataSource/AISyntheticBigram', cooker
sys.argv = [str(snapshot), '--base', str(base), '--output', str(output), '--rules', str(rules)]
module.main()
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def offline(path):
    path = Path(path).resolve(strict=True)
    require(path.is_file(), f'Not a database file: {path}')
    for suffix in ('-wal', '-journal'):
        sidecar = Path(str(path) + suffix)
        require(not sidecar.exists() or sidecar.stat().st_size == 0,
                f'Input must be checkpointed and closed: {sidecar}')
    return path


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def encoded(row):
    return (json.dumps([{'real': x.hex()} if isinstance(x, float)
                        else {'blob': x.hex()} if isinstance(x, bytes) else x for x in row],
                       ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def fingerprint(database, omit_bigrams=frozenset()):
    """Exact schema and table content, including original rowids and float bits."""
    with readonly(database) as db:
        db.execute('PRAGMA query_only=ON')
        schema = db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema '
                            'ORDER BY type,name').fetchall()
        tables = {}
        for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            quoted = '"' + name.replace('"', '""') + '"'
            h, count = hashlib.sha256(), 0
            for row in db.execute('SELECT rowid,* FROM ' + quoted + ' ORDER BY rowid'):
                if name == 'bigrams' and row[0] in omit_bigrams:
                    continue
                h.update(encoded(row))
                count += 1
            tables[name] = {'rows': count, 'sha256': h.hexdigest()}
    return {'schema_sha256': hashlib.sha256(encoded(schema)).hexdigest(), 'tables': tables}


def materialize(source, target, selected):
    """Delete only the freshly selected exact rows in a new isolated copy."""
    require(not target.exists() and not target.is_symlink(), 'Target already exists')
    removed = {row['rowid'] for row in selected}
    require(len(removed) == len(selected), 'Duplicate selected rowid')
    before = digest(source)
    expected = fingerprint(source, removed)
    # Exclusive creation also rejects an accidental race or dangling target link.
    with source.open('rb') as src, target.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    with closing(sqlite3.connect(target)) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        with db:
            for row in selected:
                values = db.execute('SELECT qstring,previous,current,probability '
                                    'FROM bigrams WHERE rowid=?', (row['rowid'],)).fetchone()
                wanted = (row['qstring'], row['previous'], row['current'], row['probability'])
                require(values == wanted, f"Selected row changed: {row['rowid']}")
                db.execute('DELETE FROM bigrams WHERE rowid=?', (row['rowid'],))
            require(db.total_changes == len(selected), 'Unexpected deleted-row count')
        db.execute('VACUUM')
        require(db.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'Integrity failure')
    require(fingerprint(target) == expected, 'Schema or preserved rows changed')
    require(digest(source) == before, 'Input DB changed')
    return {'input_sha256': before, 'output_sha256': digest(target),
            'selected_rows': len(selected), 'all_other_rows_and_rowids_preserved': True,
            'integrity_check': 'ok', 'content': expected}


def write_tsv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ['rowid', 'reason'],
                                delimiter='\t')
        writer.writeheader()
        writer.writerows(rows)


def selected_hash(rows):
    text = ''.join(str(i) + '\n' for i in sorted(r['rowid'] for r in rows))
    return hashlib.sha256(text.encode('ascii')).hexdigest()


def preflight(args, receipt):
    source = args.source_root.resolve(strict=True)
    base = offline(args.base)
    output = args.output.resolve()
    require(not args.output.exists() and not args.output.is_symlink(), 'Output already exists')
    require(output.is_relative_to(LOCAL_BUILDS.resolve()) and output != LOCAL_BUILDS.resolve(),
            'Output must be a new directory under this repository Installer/local-builds')
    require(not output.is_relative_to(source), 'Output must not be inside the source checkout')
    require(sys.version_info >= (3, 11) and sys.platform != 'win32',
            'The preserved Unigram generator requires Python 3.11+ and Unix resource')
    require(digest(base) == receipt['unigram']['base_sha256'],
            'Wrong AI-segmented base: this replay profile does not accept arbitrary or formal DBs')
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    require(revision == receipt['evaluated_core_commit'], 'Wrong pinned source revision')
    for path, expected in receipt['generator_dependencies_sha256'].items():
        require(digest(source / path) == expected, f'Pinned dependency changed: {path}')
    for path, field in (('unigram-generator.snapshot.py', 'original_generator_sha256'),
                        ('action-combination-rules.json', 'original_unigram_rules_sha256')):
        require(digest(HERE / path) == receipt[field], f'Archived rules changed: {path}')
    metadata = source / 'DataSource/AISyntheticBigram/review/gpt-cut-isolated/inputs.json'
    require(digest(metadata) == receipt['original_base_guard_metadata_sha256'],
            'Approved snapshot metadata changed')
    require(digest(FORMAL) == receipt['formal_database']['sha256'], 'Unexpected formal DB identity')
    require(digest(source / FORMAL.relative_to(REPOSITORY)) == receipt['formal_database']['sha256'],
            'Unexpected reference DB in pinned source')
    reference = offline(args.reference) if args.reference else None
    if reference:
        require(digest(reference) == receipt['final']['sha256'], 'Wrong retained reference DB')
    return source, base, output, reference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True,
                        help='verified checkout containing frozen training and approved-base metadata')
    parser.add_argument('--base', type=Path, required=True, help='unmodified AI-segmented base DB')
    parser.add_argument('--output', type=Path, required=True, help='new Installer/local-builds directory')
    parser.add_argument('--reference', type=Path, help='optional retained final DB for exact content comparison')
    args = parser.parse_args()
    receipt = json.loads((HERE / 'provenance.json').read_text(encoding='utf-8'))
    policy = json.loads((HERE / 'bigram-pruning-policy.json').read_text(encoding='utf-8'))
    require(policy.get('schema') == 1 and policy.get('profile') == 'retained-isolated-v1',
            'Unsupported policy profile')
    require(policy['stages'] == [s['stage'] for s in receipt['bigram_stages']], 'Stage order changed')
    source, base, output, reference = preflight(args, receipt)
    source_formal = source / FORMAL.relative_to(REPOSITORY)
    protected = {base: digest(base), FORMAL: digest(FORMAL), source_formal: digest(source_formal)}
    if reference:
        protected[reference] = digest(reference)
    for relative in receipt['generator_dependencies_sha256']:
        path = source / relative
        protected[path] = digest(path)
    source_inputs = list((source / 'DataSource/chichi77Collection').glob('phrase.*.tsv'))
    source_inputs += [source / 'DataSource/McBopomofo/phrase.occ']
    source_inputs += [source / 'DataSource/AISyntheticBigram' / name for name in (
        'common-phrase-unigram.tsv', 'common-unigram-supplement.tsv', 'search-trend-unigram-source.txt',
        'review/gpt-cut-isolated/inputs.json')]
    source_inputs += [source / 'Source/Distributions/Takao/DatabaseCooker' / name for name in (
        'unigram_collisions.py', 'training_name_markers.py')]
    for path in source_inputs:
        protected[path] = digest(path)
    protected[Path(__file__)] = digest(Path(__file__))
    for name in ('unigram-generator.snapshot.py', 'action-combination-rules.json',
                 'bigram-pruning-policy.json', 'select_bigram_rows.py', 'provenance.json'):
        protected[HERE / name] = digest(HERE / name)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'inputs.json', {'profile': policy['profile'], 'source_revision': receipt['evaluated_core_commit'],
        'base_sha256': digest(base), 'formal_sha256': digest(FORMAL),
        'program_sha256': digest(Path(__file__)), 'protected_inputs': {str(p): h for p, h in protected.items()},
        'python': sys.version, 'sqlite': sqlite3.sqlite_version,
        'status': 'isolated reproduction; no production writes or automatic adoption'})
    print('Generating common Unigrams from the frozen AI base; see unigram-generation.log', flush=True)
    unigrams = output / 'unigrams'
    with (output / 'unigram-generation.log').open('w', encoding='utf-8') as log:
        subprocess.run([sys.executable, '-B', '-c', UNIGRAM_CHILD,
                        str(HERE / 'unigram-generator.snapshot.py'), str(source), str(base), str(unigrams),
                        str(HERE / 'action-combination-rules.json')], stdout=log, stderr=subprocess.STDOUT, check=True)
    generated = json.loads((unigrams / 'generation-summary.json').read_text(encoding='utf-8'))
    require(generated['unigram_additions'] == receipt['unigram']['retained_additions'],
            'Unigram reproduction differs; inspect generated evidence rather than force a count')
    require(generated['bigram_additions'] == 0, 'Unexpected new Bigram')
    require(all(generated['existing_tables_preserved'].values()), 'Base rows changed')
    current = unigrams / 'candidate.db'
    stage_summaries = []
    print(f"Generated {generated['unigram_additions']} Unigrams; starting sequential Bigram rules", flush=True)
    for index, stage in enumerate(receipt['bigram_stages'], 1):
        name = stage['stage']
        folder = output / 'stages' / f'{index:02d}-{name}'
        folder.mkdir(parents=True, exist_ok=False)
        print(f'{name}: recomputing selected rows from {current.name}', flush=True)
        model = Model(current, policy)
        rows = select_rows(model, name)
        identity = selected_hash(rows)
        require(len(rows) == stage['removed_rows'] and identity == stage['selected_rowids_sha256'],
                f'{name} differs from the frozen profile; no deletion performed for this stage')
        changed = model.ordinary_changes(rows)
        require(name == 'whole' or changed == 0, f'{name}: ordinary node state changed')
        write_tsv(folder / 'selected.tsv', rows)
        target = folder / 'candidate.db'
        preservation = materialize(current, target, rows)
        summary = {'stage': name, **preservation, 'selected_rowids_sha256': identity,
                   'ordinary_local_state_changes': changed,
                   'reasons': dict(Counter(row['reason'] for row in rows)),
                   'matches_historical_file_bytes': preservation['output_sha256'] == stage['output_sha256']}
        write_json(folder / 'preservation.json', summary)
        stage_summaries.append(summary)
        current = target
        print(f"{name}: removed {len(rows)}, remaining {summary['content']['tables']['bigrams']['rows']}", flush=True)
        del model, rows
        gc.collect()
    model = Model(current, policy)
    audit = audit_whole_context(model)
    audit_summary = {'reviewed_rows': len(audit),
                     'local_screen_rows': sum(r['loose_screen_passed'] for r in audit),
                     'stricter_context_screen_rows': sum(r['passes_stricter_screen'] for r in audit),
                     'decision': 'all retained; audit never deletes rows'}
    for key in ('reviewed_rows', 'local_screen_rows', 'stricter_context_screen_rows'):
        require(audit_summary[key] == receipt['full_word_followup'][key], f'Whole audit differs: {key}')
    write_tsv(output / 'whole-word-review.tsv', audit)
    require(len(model.unigrams) == receipt['final']['unigrams']
            and len(model.rows) == receipt['final']['bigrams'], 'Final counts differ')
    del model, audit
    gc.collect()
    final = output / 'candidate.db'
    with current.open('rb') as src, final.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    final_content = fingerprint(final)
    same_content = None
    if reference:
        same_content = final_content == fingerprint(reference)
        require(same_content, 'Final schema, rows, rowids or float values differ from retained model')
    final_sha256 = digest(final)
    require(final_sha256 == receipt['final']['sha256'] or same_content is True,
            'Final bytes differ and no content-verified reference is available; provide --reference')
    for path, before in protected.items():
        require(digest(path) == before, f'Protected input changed: {path}')
    result = {'status': 'reproduced isolated model; not adopted',
              'candidate': str(final), 'candidate_sha256': final_sha256, 'candidate_bytes': final.stat().st_size,
              'profile': policy['profile'], 'unigram_additions': generated['unigram_additions'],
              'bigram_removed': sum(s['selected_rows'] for s in stage_summaries),
              'unigrams': final_content['tables']['unigrams']['rows'],
              'bigrams': final_content['tables']['bigrams']['rows'], 'stages': stage_summaries,
              'whole_word_audit': audit_summary, 'content': final_content,
              'matches_historical_file_bytes': final_sha256 == receipt['final']['sha256'],
              'reference_content_identical': same_content, 'protected_inputs_unchanged': True,
              'formal_database_modified': False,
              'validation_note': 'Structural reproduction only. Native regression is separate; this does not pass the formal adoption gate.',
              'historical_formal_action_delta': receipt['final']['formal_delta']}
    write_json(output / 'summary.json', result)
    print(json.dumps({k: result[k] for k in ('candidate_sha256', 'unigram_additions', 'bigram_removed',
          'unigrams', 'bigrams', 'matches_historical_file_bytes', 'reference_content_identical', 'status')},
          ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
