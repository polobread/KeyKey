#!/usr/bin/env python3
"""Verify preserved selectors against frozen local evidence; never write a DB.

Original tool, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
Historical counts are receipts for these hashes, not quotas for fresh models.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
from pathlib import Path

from select_bigram_rows import Model, audit_whole_context, digest, select_rows

HERE = Path(__file__).resolve().parent


def require(actual, expected, label):
    if actual != expected:
        raise ValueError(f'{label}: expected {expected!r}, got {actual!r}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-root', type=Path, required=True,
                        help='local action-combinations-v1 evidence directory')
    args = parser.parse_args()
    receipt = json.loads((HERE / 'provenance.json').read_text(encoding='utf-8'))
    policy = json.loads((HERE / 'bigram-pruning-policy.json').read_text(encoding='utf-8'))
    for filename, field in (
        ('unigram-generator.snapshot.py', 'original_generator_sha256'),
        ('action-combination-rules.json', 'original_unigram_rules_sha256'),
    ):
        require(digest(HERE / filename), receipt[field], filename)
    for stage in receipt['bigram_stages']:
        database = args.evidence_root / stage['input_relative_to_evidence_root']
        output = args.evidence_root / stage['output_relative_to_evidence_root']
        require(digest(database), stage['input_sha256'], f"{stage['stage']} input")
        require(digest(output), stage['output_sha256'], f"{stage['stage']} output")
        model = Model(database, policy)
        rows = select_rows(model, stage['stage'])
        require(len(rows), stage['removed_rows'], f"{stage['stage']} count")
        identities = ''.join(str(i) + '\n' for i in sorted(r['rowid'] for r in rows))
        selected_hash = hashlib.sha256(identities.encode('ascii')).hexdigest()
        require(selected_hash, stage['selected_rowids_sha256'], f"{stage['stage']} rowids")
        changed = model.ordinary_changes(rows)
        if stage['stage'] != 'whole':
            require(changed, 0, f"{stage['stage']} local node states")
        require(digest(database), stage['input_sha256'], f"{stage['stage']} unchanged")
        print(json.dumps({'stage': stage['stage'], 'selected_rows': len(rows),
                          'selected_rowids_sha256': selected_hash,
                          'ordinary_local_state_changes': changed, 'passed': True}), flush=True)
        del model, rows
        gc.collect()
    database = args.evidence_root / receipt['bigram_stages'][-1]['output_relative_to_evidence_root']
    model = Model(database, policy)
    require(len(model.unigrams), receipt['final']['unigrams'], 'final Unigrams')
    require(len(model.rows), receipt['final']['bigrams'], 'final Bigrams')
    audit = audit_whole_context(model)
    expected = receipt['full_word_followup']
    require(len(audit), expected['reviewed_rows'], 'whole audit count')
    loose = sum(r['loose_screen_passed'] for r in audit)
    strict = sum(r['passes_stricter_screen'] for r in audit)
    require(loose, expected['local_screen_rows'], 'whole loose screen')
    require(strict, expected['stricter_context_screen_rows'], 'whole stricter screen')
    require(digest(database), receipt['final']['sha256'], 'final unchanged')
    print(json.dumps({'stage': 'whole-audit', 'reviewed_rows': len(audit),
                      'loose_screen_rows': loose, 'stricter_screen_rows': strict,
                      'passed': True}), flush=True)
    print('PASS: frozen rule replay; no model was rebuilt or adopted.', flush=True)


if __name__ == '__main__':
    main()
