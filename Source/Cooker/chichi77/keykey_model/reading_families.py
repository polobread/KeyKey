"""Source-backed input variants within an observed lexical/grammatical sense.

Original code, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
"""
from collections import Counter,defaultdict
from functools import lru_cache
import json
from .readings import reading,query_for_reading


TONES='ˊˇˋ˙'


def base_sound(query):return reading(query).rstrip(TONES)


def validate_policy(policy,review):
    if (policy.get('schema')!=2 or policy.get('policy')!='observed-sense-families-v2'
            or not isinstance(policy.get('degree_prefixes'),list)
            or not all(isinstance(p,str) and p for p in policy['degree_prefixes'])
            or not isinstance(policy.get('reduplicative_negative'),str)
            or not policy['reduplicative_negative']):
        raise ValueError('Invalid sense-family Bigram reading policy')
    family=policy.get('input_families',{})
    for key in ('neutral_tone','retained_aliases'):
        if not isinstance(family.get(key),bool):raise ValueError('Invalid input family option: '+key)
    if family.get('require_reviewed_neutral_family') is not True:
        raise ValueError('Neutral input variants require reviewed grammatical-family evidence')
    grammar=policy.get('grammar',{})
    for key in ('sandhi_characters','terminal_particles','initial_interjections'):
        if not isinstance(grammar.get(key),str):raise ValueError('Invalid grammar class: '+key)
    if not isinstance(grammar.get('sense_roles'),list):raise ValueError('Missing grammatical sense roles')
    if not isinstance(grammar.get('source_alias_roles'),list):raise ValueError('Missing source alias roles')
    for role in grammar['source_alias_roles']:
        if (not isinstance(role.get('characters'),str) or not role['characters']
                or role.get('position') not in ('any','suffix')
                or not isinstance(role.get('requires_any',''),str)):
            raise ValueError('Invalid source alias role')
    for role in grammar['sense_roles']:
        if not isinstance(role.get('name'),str) or len(role.get('character',''))!=1:
            raise ValueError('Invalid grammatical sense role')
        triggers=role.get('trigger_readings',[]);allowed=role.get('input_readings',[])
        if not triggers or not set(triggers)<=set(allowed) or len(set(allowed))<2:
            raise ValueError('Invalid one-way sense trigger: '+role['name'])
        for sound in allowed:query_for_reading(sound)
        reviewed=any(set(values)==set(allowed) for chars in review['specific_allowed'].values()
                     for character,values in chars.items() if character==role['character'])
        if not reviewed:raise ValueError('Sense role lacks an existing reviewed reading family: '+role['name'])


class ReadingFamilies:
    """Factorized paired witnesses; never enumerate a character-reading product.

    A factor is a tuple of complete alternative query fragments. Alternatives
    inside one source word stay correlated, even across GPT token boundaries.
    Matching only retains rows already present in the input model.
    """
    def __init__(self,lexicon,exact,aliases,policy,review):
        validate_policy(policy,review)
        self.lexicon=lexicon;self.exact=exact;self.aliases=aliases;self.policy=policy;self.review=review
        self.patterns=defaultdict(set);self.counts=Counter();self.source_examples={}
        self.neutral_families=defaultdict(list)
        for characters in review['specific_allowed'].values():
            for char,sounds in characters.items():
                options={query_for_reading(v) for v in sounds}
                if (len(options)>1 and any(v.endswith('˙') for v in sounds)
                        and len({base_sound(q) for q in options})==1):
                    self.neutral_families[char].append(options)
        self.roles=[]
        for role in policy['grammar']['sense_roles']:
            self.roles.append((role['name'],role['character'],
                {query_for_reading(v) for v in role['trigger_readings']},
                tuple(sorted(query_for_reading(v) for v in role['input_readings']))))

    def alias(self,q):
        return self.aliases.get(q,q) if self.policy['input_families']['retained_aliases'] else q

    def role_permits_alias(self,word,index,a,b):
        char=word[index];grammar=self.policy['grammar']
        allowed={query_for_reading(v) for v in self.review['specific_allowed'].get(word,{}).get(char,[])}
        if {a,b}<=allowed:return True
        if char in grammar['sandhi_characters']:return True
        for role in grammar['source_alias_roles']:
            if char not in role['characters']:continue
            if role['position']=='suffix' and index!=len(word)-1:continue
            if role.get('requires_any') and not any(c in word for c in role['requires_any']):continue
            return True
        return False

    @lru_cache(maxsize=20000)
    def source_variants(self,word,observed):
        if len(word)<2 or observed not in self.exact.get(word,{}):return (observed,)
        source=sorted({q for q,_ in self.lexicon.words.get(word,()) if q in self.exact[word]})
        accepted=[]
        for candidate in source:
            valid=True
            for i in range(len(word)):
                a=observed[2*i:2*i+2];b=candidate[2*i:2*i+2]
                if a==b:continue
                if self.alias(a)==self.alias(b) and self.role_permits_alias(word,i,a,b):continue
                if (not self.policy['input_families']['neutral_tone'] or base_sound(a)!=base_sound(b)
                        or not (reading(a).endswith('˙') or reading(b).endswith('˙'))):
                    valid=False;break
                if not any({a,b}<=group for group in self.neutral_families.get(word[i],())):
                    valid=False;break
                if not self.role_permits_alias(word,i,a,b):valid=False;break
                # A neutral pronunciation cannot bridge two distinct full-tone
                # senses. Underlying full-tone identity must be unique here.
                full={self.alias(q[2*i:2*i+2]) for q in source
                      if base_sound(q[2*i:2*i+2])==base_sound(a)
                      and not reading(q[2*i:2*i+2]).endswith('˙')}
                if len(full)!=1:valid=False;break
            if valid:accepted.append(candidate)
        return tuple(sorted(set(accepted)|{observed}))

    def spans(self,words,queries,starts,ends):
        text=''.join(words);query=''.join(queries);spans=[];covered=set()
        try:pieces=self.lexicon.segment(text,[query[i:i+2] for i in range(0,len(query),2)])
        except ValueError:pieces=[]
        boundaries={0,len(text)}
        if pieces:
            for piece in pieces:boundaries.update((piece['start'],piece['start']+piece['length']))
        else:
            at=0
            for word in words:at+=len(word);boundaries.add(at)
        def add(start,end,options,kind):
            options=tuple(sorted(set(options)))
            if len(options)<2 or any(i in covered for i in range(start,end)):return
            if any(len(q)!=2*(end-start) for q in options):raise ValueError('Family query/span length differs')
            if query[2*start:2*end] not in options:return
            spans.append((start,end,options,kind));covered.update(range(start,end));self.counts[kind]+=1
        # Existing reviewed sense allowances apply only at their actual anchor.
        for anchor,characters in self.review['specific_allowed'].items():
            if not any(len(v)>1 for v in characters.values()):continue
            at=text.find(anchor)
            while at>=0:
                # A reviewed word is not a substring rule: never take its
                # ending from the middle of another complete source word.
                if at in boundaries and at+len(anchor) in boundaries:
                    for offset,char in enumerate(anchor):
                        sounds=characters.get(char,[]);position=at+offset
                        options=[query_for_reading(v) for v in sounds]
                        if len(options)>1:add(position,position+1,options,'reviewed-lexical-sense')
                at=text.find(anchor,at+1)
        for piece in pieces:
            options=self.source_variants(piece['text'],piece['query'])
            add(piece['start'],piece['start']+piece['length'],options,'complete-source-variant')
        offset=0;grammar=self.policy['grammar']
        for index,(word,q) in enumerate(zip(words,queries,strict=True)):
            size=len(word)
            # A disambiguating reading licenses this sense's input family. A
            # generic reading does not trigger the reverse inference of sense.
            if size==1:
                for name,char,triggers,options in self.roles:
                    if word==char and q in triggers:add(offset,offset+1,options,'grammar-sense:'+name)
            for i,char in enumerate(word):
                if char not in grammar['sandhi_characters']:continue
                current=q[2*i:2*i+2];group=self.aliases.get(current)
                if group:
                    options=[other for other,value in self.aliases.items()
                             if value==group and base_sound(other)==base_sound(current)]
                    add(offset+i,offset+i+1,options,'grammatical-sandhi')
            repeated=len(set(word))==1 and word[0] in grammar['initial_interjections']
            terminal=size==1 and word in grammar['terminal_particles'] and index==len(words)-1 and ends
            initial=size==1 and word in grammar['initial_interjections'] and index==0 and starts
            if terminal or initial or repeated:
                parts=[q[i:i+2] for i in range(0,len(q),2)]
                # Keep repeated interjections uniform rather than generating
                # independent tone choices for every repeated character.
                if len(set(parts))==1:
                    options={q,query_for_reading(base_sound(parts[0])+'˙')*size}
                    if word[0] in grammar['initial_interjections']:
                        options.add(query_for_reading(base_sound(parts[0]))*size)
                    add(offset,offset+size,options,'grammatical-particle')
            offset+=size
        return sorted(spans)

    def observe_tokens(self,words,queries,starts,ends,example=('',0)):
        # Unknown readings split observations without manufacturing boundaries.
        begin=0
        while begin<len(words):
            if queries[begin] is None:begin+=1;continue
            end=begin+1
            while end<len(words) and queries[end] is not None:end+=1
            self._observe_known(words[begin:end],queries[begin:end],starts and begin==0,
                                ends and end==len(words),example)
            begin=end

    def _observe_known(self,words,queries,starts,ends,example):
        query=''.join(queries);spans=self.spans(words,queries,starts,ends)
        if not spans:return
        offsets=[0]
        for word in words:offsets.append(offsets[-1]+len(word))
        edges=[(i,i+2,words[i],words[i+1]) for i in range(len(words)-1)]
        if starts:edges.insert(0,(0,1,'',words[0]))
        if ends:edges.append((len(words)-1,len(words),words[-1],''))
        for left,right,a,b in edges:
            start,finish=offsets[left],offsets[right];at=start;factors=[]
            for x,y,options,kind in spans:
                lo,hi=max(start,x),min(finish,y)
                if lo>=hi:continue
                if at<lo:factors.append((query[2*at:2*lo],))
                factors.append(tuple(sorted({q[2*(lo-x):2*(hi-x)] for q in options})));at=hi
            if at<finish:factors.append((query[2*at:2*finish],))
            if not any(len(factor)>1 for factor in factors):continue
            pattern=tuple(factors)
            self.patterns[a,b].add(pattern);self.source_examples.setdefault((a,b,pattern),example)

    def observe_counted_pair(self,a,b,qa,qb,terminal_evidence):
        words=[w for w in (a,b) if w];queries=[q for w,q in ((a,qa),(b,qb)) if w]
        # Boundary witnesses are already frozen by the source adapter. A
        # terminal-particle reading at this source's EOS can support its input
        # variant in another edge, without inventing a new boundary or word.
        terminal=(not b) or (b and (qb,'$') in terminal_evidence.get((b,''),set()))
        self.observe_tokens(words,queries,not a,bool(terminal),('counted-source',0))

    def matches(self,a,b,qa,qb):
        query=(qa if a else '')+(qb if b else '')
        for pattern in self.patterns.get((a,b),()):
            at=0;valid=True
            for choices in pattern:
                length=len(choices[0])
                if query[at:at+length] not in choices:valid=False;break
                at+=length
            if valid and at==len(query):return True
        return False

    def write(self,env):
        path=env.output/'sources/bigram-sense-family-evidence.jsonl'
        with path.open('x') as stream:
            for (a,b),patterns in sorted(self.patterns.items()):
                for pattern in sorted(patterns):
                    stream.write(json.dumps({'previous':a,'current':b,'factors':pattern,
                        'example':self.source_examples[a,b,pattern]},ensure_ascii=False)+'\n')
        summary={'policy':'source-backed-sense-family-v1','text_pairs':len(self.patterns),
                 'patterns':sum(map(len,self.patterns.values())),'span_evidence':dict(self.counts),
                 'whole_source_variant_cache':self.source_variants.cache_info()._asdict(),
                 'new_bigrams_constructed':0}
        env.write_json('sources/bigram-sense-family-summary.json',summary)
        return summary
