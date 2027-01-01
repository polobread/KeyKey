"""Retained model rules; original Chui-Ping Cheng MIT code, modular Python port."""
from __future__ import annotations
from collections import Counter,defaultdict
import re
from .evidence import boundary_training_support
def filter_common_unigrams(unigrams, pool_rows, rules, base_path, env):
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
    bounded_support, boundary_evidence = boundary_training_support(needed, base_path, env)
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
