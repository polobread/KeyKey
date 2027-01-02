"""Typed-reading family routing and explicit counterfactual input views (MIT)."""
from collections import defaultdict
from copy import deepcopy
import re
from .corpus import HAN
from .readings import query_for_reading

class FamilyIndex(dict):
    def __init__(self,groups):
        super().__init__();ids=set();queries=set();self.by_character=defaultdict(list);self.by_query={};self.groups=groups
        for i,g in enumerate(groups):
            if not re.fullmatch(r"[a-z][a-z0-9_-]*",g['id']) or g['id'] in ids:raise ValueError('Invalid/duplicate context family ID')
            ids.add(g['id']);chars=g['characters'];query=query_for_reading(g['reading'])
            if len(chars)<2 or len(set(chars))!=len(chars):raise ValueError('Context family needs distinct characters')
            if query in queries:raise ValueError('Same-reading characters must share one context family')
            queries.add(query);self.by_query[query]=i
            for char in chars:
                if not HAN.fullmatch(char):raise ValueError('Non-character context family')
                self[query,char]=i;self.by_character[char].append(i)
    def source_candidates(self,char,query):
        found=self.get((query,char))
        if found is not None:return [found]
        choices=self.by_character.get(char,[])
        return choices if len(choices)==1 else []

    def deferred_positions(self,text,queries,targets):
        result=[]
        for i,char in enumerate(text):
            if char not in self.by_character or str(i) in targets:continue
            actual=self.by_query.get(queries[i])
            # Preserve out-of-family gold as a zero-weight native negative. It
            # must still expose wrong-to-wrong changes, not become fit/safety gold.
            if actual is not None and char not in self.groups[actual]['characters']:continue
            result.append(i)
        return result


def alternate_runs(runs,groups,index):
    """One alternate condition per shared-reading rotation, never per word patch.
    Source text/split/position are unchanged. The actual query chooses its family.
    Only changed target positions enter synthetic calibration/training snapshots.
    """
    from .context_diagnostics import reading_record
    maximum=max((len(v) for v in index.by_character.values()),default=1)
    result=[]
    for rotation in range(1,maximum):
        changed=0;view=[]
        for run in runs:
            copy=deepcopy(run);copy['targets']={};copy['input_view']='reading-confusion-'+str(rotation)
            for p,t in run['targets'].items():
                char=run['text'][int(p)];choices=index.by_character[char]
                if len(choices)<=rotation:continue
                group=choices[(choices.index(t['group'])+rotation)%len(choices)]
                query=query_for_reading(groups[group]['reading'])
                copy['queries'][int(p)]=query
                metadata=reading_record(run['source_queries'][int(p)],query,groups[group],t['reading_evidence'])
                metadata.update({k:v for k,v in t.get('reading',{}).items() if k.startswith('lexicon_initial_') or k.startswith('source_token_')})
                metadata.update(origin='simulated_input_reading',input_simulated=True,
                                source_label_group=groups[t['group']]['id'],source_label_query=run['queries'][int(p)])
                copy['targets'][p]={**deepcopy(t),'group':group,'reading':metadata}
                changed+=1
            copy['deferred']=[i for i,c in enumerate(copy['text']) if c in index.by_character and str(i) not in copy['targets']]
            view.append(copy)
        if changed:result.append(('reading-confusion-'+str(rotation),view))
    return result
