"""Bounded lexical paths checked in the complete word's sense context (MIT)."""
from functools import lru_cache
from .readings import reading


def compatible(word, query, vocabulary):
    return len(query)==2*len(word) and all(
        query[2*i:2*i+2] in vocabulary.get(char,{}) for i,char in enumerate(word))


def valid_paths(word, vocabulary, policy, exact, limit):
    """Prefer fewest valid lexical components; rejected longer components cannot hide a path.

    The beam is bounded after sense checks. It never enumerates the Cartesian
    product of all character pronunciations as a separate vocabulary source.
    """
    if limit<1:raise ValueError('Reading path limit must be positive')
    layers=[{} for _ in range(len(word)+1)];layers[0]['']=(0,0.0,())
    geographic=policy.geographic(word)
    allowed={}
    def accepts(start, part, query):
        if not compatible(part,query,vocabulary):return False
        if start==0 and part==word and query in exact.get(word,{}):return True
        for i in range(len(part)):
            position=start+i;q=query[2*i:2*i+2];key=position,q
            if key not in allowed:
                allowed[key]=geographic or not policy.syllable_reasons(reading(q),word,position)
            if not allowed[key]:return False
        return True
    for end in range(1,len(word)+1):
        options={}
        for start in range(end):
            part=word[start:end]
            if not layers[start] or part not in vocabulary:continue
            for query,score in sorted(vocabulary[part].items()):
                if not accepts(start,part,query):continue
                for prefix,(count,total,parts) in layers[start].items():
                    value=(count+1,total+score,(*parts,part));joined=prefix+query
                    previous=options.get(joined)
                    rank=lambda item:(item[0],-item[1],tuple(-len(p) for p in item[2]),item[2])
                    if previous is None or rank(value)<rank(previous):options[joined]=value
        ordered=sorted(options.items(),key=lambda item:(item[1][0],-item[1][1],item[0]))
        layers[end]=dict(ordered[:limit])
    accepted=[(q,count,parts,score) for q,(count,score,parts) in layers[-1].items()
              if not policy.reasons(q,word,exact)]
    minimum=min((count for _,count,_,_ in accepted),default=0)
    return [(q,parts,score) for q,count,parts,score in accepted if count==minimum]


class ReadingResolver:
    """Validate observed context readings without promoting them to trusted overrides."""
    def __init__(self,vocabulary,policy,exact,limit=8):
        self.vocabulary=vocabulary;self.policy=policy;self.exact=exact;self.limit=limit
        self.resolve=lru_cache(maxsize=50000)(self._resolve)

    def _resolve(self,word,preferred):
        trusted=[q for q in self.exact.get(word,{}) if compatible(word,q,self.vocabulary)]
        if preferred in trusted:return preferred,'trusted-source',()
        if trusted:
            scores=self.vocabulary.get(word,{})
            q=min(trusted,key=lambda q:(-scores.get(q,float('-inf')),q))
            return q,'trusted-source-alternative',()
        if compatible(word,preferred,self.vocabulary) and not self.policy.reasons(preferred,word,self.exact):
            return preferred,'context-observation',()
        paths=valid_paths(word,self.vocabulary,self.policy,self.exact,self.limit)
        if paths:
            q,parts,_=paths[0]
            return q,'sense-checked-component-fallback',parts
        return None,'unresolved-sense-checked-reading',()
