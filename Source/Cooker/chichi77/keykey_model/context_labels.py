"""Boundary-aligned source reading and grammatical label evidence (MIT)."""
from collections import defaultdict
from pathlib import Path
from .readings import query_for_reading

class LabelPolicy:
    def __init__(self, lexicon, groups, rules, trusted_mappings=None):
        self.lexicon,self.groups,self.rules=lexicon,groups,rules
        self.weights=rules["evidence_weights"]
        self.source_token_cache={}
        self.trusted={}
        if trusted_mappings is not None:
            for line in Path(trusted_mappings).read_text().splitlines():
                fields=line.split()
                if fields and len(fields)-1==len(fields[0]):
                    try:q="".join(query_for_reading(v) for v in fields[1:])
                    except ValueError:continue
                    self.trusted.setdefault(fields[0],[]).append((q,0))
        else:
            self.trusted=lexicon.words
        self.modifiers=set()
        self.verbs=set()
        self.learned={}
        neutral=query_for_reading("ㄉㄜ˙")
        # Whole raw-dictionary adverbials are evidence. Never interpret arbitrary
        # name prefixes (e.g. 太...) as degree morphology.
        for word,entries in self.trusted.items():
            if len(word)>1 and word.endswith("地") and any(q[-2:]==neutral for q,_ in entries):
                self.modifiers.add(word[:-1])

    def learn(self, articles, iter_runs):
        mods,verbs=defaultdict(set),defaultdict(set)
        blocked=set(self.rules["non_predicate_tokens"])
        strict=self.rules["adjective_degree_markers"]
        for article in articles:
            if article["split"]!="train":
                raise ValueError("Role discovery may only read the training split")
            for words in iter_runs(article["cut"]):
                for i,word in enumerate(words):
                    for prefix in self.rules["embedded_degree_markers"]:
                        if word.startswith(prefix) and len(word)>len(prefix):
                            stem=word[len(prefix):]
                            if stem not in blocked:mods[stem].add(article["id"])
                    if word in strict:
                        stem=""
                        for following in words[i+1:i+4]:
                            if following in blocked or following in ("的","得","地"):break
                            stem+=following
                            if len(stem)<=6:mods[stem].add(article["id"])
                    if word=="的" and i+1<len(words) and words[i+1] in self.rules["manner_nouns"]:
                        for size in range(1,min(i,3)+1):
                            stem="".join(words[i-size:i])
                            if len(stem)<=6 and not any(c in stem for c in "的得地"):
                                mods[stem].add(article["id"])
                    if i+1<len(words) and word in self.rules["verb_prefixes"]:
                        following=words[i+1]
                        if len(following)<=4 and following not in blocked:
                            verbs[following].add(article["id"])
                    if word in self.rules["aspect_markers"] and i and words[i-1] not in blocked:
                        verbs[words[i-1]].add(article["id"])
        minimum=self.rules["minimum_role_documents"]
        self.modifiers.update(w for w,docs in mods.items() if len(docs)>=minimum and
                              not all(c in self.rules["numerals"] for c in w))
        self.verbs.update(w for w,docs in verbs.items() if len(docs)>=minimum)
        # Additional role evidence keeps full source-token boundaries. A fused
        # A的方式 frame alone is insufficient: at least one independent strict
        # degree observation and two distinct documents are required.
        strict_docs,manner_docs=defaultdict(set),defaultdict(set)
        degree=self.rules.get("trusted_degree_markers",self.rules["embedded_degree_markers"])
        for article in articles:
            for words in iter_runs(article["cut"]):
                boundaries=[0]
                for word in words:boundaries.append(boundaries[-1]+len(word))
                text="".join(words)
                for j,start in enumerate(boundaries[:-1]):
                    for end in boundaries[j+1:j+5]:
                        value=text[start:end]
                        if len(value)>12:break
                        for marker in degree:
                            if value.startswith(marker) and 1<=len(value)-len(marker)<=6:
                                stem=value[len(marker):]
                                if (stem not in blocked and not any(c in stem for c in "的得地")
                                        and stem in self.lexicon.words and value not in self.trusted):
                                    strict_docs[stem].add(article["id"])
                        for noun in self.rules["manner_nouns"]:
                            tail="的"+noun
                            if value.endswith(tail):
                                stem=value[:-len(tail)]
                                if (stem and len(stem)<=6 and stem not in blocked
                                        and not any(c in stem for c in "的得地")
                                        and stem in self.lexicon.words):
                                    manner_docs[stem].add(article["id"])
        added={stem for stem,docs in strict_docs.items()
               if len(docs)>=minimum or (len(docs)>=1 and manner_docs[stem]
                                          and len(docs|manner_docs[stem])>=minimum)}
        self.modifiers.update(added)
        self.compositional_roles={stem:{"degree_documents":len(strict_docs[stem]),
                                      "manner_documents":len(manner_docs[stem]),
                                      "distinct_documents":len(strict_docs[stem]|manner_docs[stem])}
                                  for stem in sorted(added)}
        self.learned={"modifiers":{w:len(d) for w,d in sorted(mods.items()) if len(d)>=minimum},
                      "verbs":{w:len(d) for w,d in sorted(verbs.items()) if len(d)>=minimum},
                      "training_articles":len(articles),"minimum_documents":minimum,
                      "compositional_roles":self.compositional_roles}

    def modifier(self,value):
        if not value:return False
        if value in self.modifiers:return True
        if any(value.startswith(p) and len(value)>len(p) for p in self.rules["embedded_degree_markers"]):
            return True
        if value.startswith("不") and value[1:] in self.modifiers:return True
        if any(value.startswith(p) and value[len(p):] in self.modifiers
               for p in self.rules["degree_markers"]):return True
        if (len(value)==4 and value[0]==value[1] and value[2]==value[3]
                and value[0]+value[2] in self.modifiers
                and not all(c in self.rules["numerals"] for c in value)):return True
        return (len(value) in (2,4) and value[:len(value)//2]==value[len(value)//2:]
                and not all(c in self.rules["numerals"] for c in value))

    def source_span(self,words,position):
        cursor=0
        boundaries=[0]
        for word in words:boundaries.append(boundaries[-1]+len(word))
        for j,word in enumerate(words):
            if cursor<=position<cursor+len(word):
                return j,word,position-cursor,boundaries
            cursor+=len(word)
        raise ValueError("Label position outside source")

    def source_aligned_piece(self,words,position,piece):
        """Resolve a shared character inside its complete original source token.
        A dictionary fragment crossing that token boundary is not lexical proof.
        This changes inferred corpus readings, never user input or the database.
        """
        char="".join(words)[position]
        if sum(char in g["characters"] for g in self.groups)<2:return piece
        _,word,inside,boundaries=self.source_span(words,position)
        if word not in self.source_token_cache:
            try:self.source_token_cache[word]=self.lexicon.segment(word)
            except ValueError:self.source_token_cache[word]=None
        parts=self.source_token_cache[word]
        if parts is None:return None
        for part in parts:
            if part["start"]<=inside<part["start"]+len(part["text"]):
                return {**part,"start":position-inside+part["start"]}
        raise ValueError("Source token reading does not cover target")

    def label(self,words,position,piece,group=None):
        text="".join(words);char=text[position]
        if group is None:
            choices=[g for g in self.groups if char in g["characters"]]
            actual=piece["query"][2*(position-piece["start"]):2*(position-piece["start"])+2]
            group=next((g for g in choices if query_for_reading(g["reading"])==actual),choices[0] if len(choices)==1 else None)
        if group is None:return None,"outside_family"
        expected=query_for_reading(group["reading"])
        at=position-piece["start"]
        entries=self.lexicon.words[piece["text"]]
        readings={q[2*at:2*at+2] for q,_ in entries}
        if not group["reading"].endswith("˙"):
            return ("whole_word",None) if expected in readings else (None,"different_reading")
        j,word,inside,boundaries=self.source_span(words,position)
        if char in ("地","得"):
            positive=False
            # Both signs use COMPLETE source-token boundaries. A neutral reading
            # in an unrelated model-generated fragment is never positive evidence.
            for start in boundaries[:j+1]:
                for end in boundaries[j+1:]:
                    if end-start>self.lexicon.max_length:break
                    candidate=text[start:end]
                    variants=self.trusted.get(candidate,[])
                    if len(candidate)>1 and variants:
                        qs={q[2*(position-start):2*(position-start)+2] for q,_ in variants}
                        if expected not in qs:
                            # A cross-token V+得 can also be a lexical 得2 form.
                            # Do not let it veto independently supported V/得/C;
                            # complete source-token senses remain protected.
                            if char=="地" or candidate==word:
                                return None,"different_lexical_reading"
                        else:positive=True
            if positive:return "whole_word_span",None
            # For a fused, unknown source token, independently known lexical
            # prefixes still veto another sense (e.g. a noun followed by a suffix).
            for start in range(inside+1):
                candidate=word[start:inside+1]
                variants=self.trusted.get(candidate,[])
                if len(candidate)>1 and variants and not any(q[-2:]==expected for q,_ in variants):
                    return None,"different_lexical_reading"
        if char=="地":
            internal=inside<len(word)-1
            left=word[:inside] or (words[j-1] if j else "")
            right=word[inside+1:] or (words[j+1] if j+1<len(words) else "")
            if internal:
                # Never borrow a modifier from a previous token to reinterpret
                # an unknown noun beginning with 地. Both internal parts must
                # independently carry positive grammatical evidence.
                predicate=(right in self.verbs or self.modifier(right))
                if inside>0 and self.modifier(left) and predicate and right not in self.rules["non_predicate_tokens"]:
                    return "grammar_internal_modifier",None
                return None,"inside_source_lexical_token"
            phrases=[]
            if inside==0:
                for size in range(1,min(j,3)+1):
                    tokens=words[j-size:j]
                    if any(t in self.rules["non_predicate_tokens"] and t not in ("有","不") for t in tokens):
                        continue
                    phrases.append("".join(tokens))
            repeated=(inside==0 and j>=2 and words[j-1]==words[j-2] and
                      not all(c in self.rules["numerals"] for c in left))
            degree=(inside==0 and j>=2 and words[j-2] in self.rules["adjective_degree_markers"])
            if right and (self.modifier(left) or any(self.modifier(v) for v in phrases) or repeated or degree):
                return "grammar_modifier",None
            return None,"unresolved_particle_or_noun"
        if char=="得":
            if len(piece["text"])>1 and expected in readings:
                return "whole_word",None
            left=word[:inside] or (words[j-1] if j else "")
            right=word[inside+1:] or (words[j+1] if j+1<len(words) else "")
            complement=(right in self.rules["complement_markers"] or self.modifier(right))
            if left in self.verbs and right and complement:
                return ("grammar_internal_complement" if 0<inside<len(word)-1 else "grammar_complement"),None
            return None,"unresolved_complement_or_other_sense"
        if len(piece["text"])>1:
            return ("whole_word",None) if expected in readings else (None,"different_lexical_reading")
        if char=="的" and piece["query"][2*at:2*at+2]==expected:return "preferred",None
        if expected not in readings:return None,"no_neutral_reading"
        return None,"unresolved_neutral_role"
