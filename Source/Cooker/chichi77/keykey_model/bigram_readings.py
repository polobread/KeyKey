"""Observe paired pronunciations in training context, without changing Unigrams.

Original code, Copyright (c) 2026 Chui-Ping Cheng. MIT License.
"""
from collections import Counter, defaultdict
from functools import lru_cache
import csv
import re
from .corpus import canonical, parse_cut
from .reading_paths import ReadingResolver
from .reading_policy import ReadingPolicy
from .readings import Lexicon
from .training_vocabulary import local_sources
from .database import connect, fingerprint


def frame_projection(word,preferred,lexicon,exact,readings,policy):
    """Reuse an attested degree-adjective sense in a productive A-not-A frame.

    Only unanimous complete source readings are evidence. Lexicalized complete
    words and ambiguous frame anchors retain the ordinary context projection.
    """
    negative=policy.get('reduplicative_negative','')
    if not negative or word in exact:return preferred,False
    size=(len(word)-len(negative))//2
    if size<1 or len(word)!=2*size+len(negative):return preferred,False
    stem=word[:size]
    if word[size:size+len(negative)]!=negative or word[size+len(negative):]!=stem:return preferred,False
    anchors=set()
    for prefix in policy.get('degree_prefixes',[]):
        whole=prefix+stem
        for q,_ in lexicon.get(whole,()):
            if q in exact.get(whole,{}):anchors.add(q[2*len(prefix):])
    if len(anchors)!=1:return preferred,False
    q=next(iter(anchors));projected=q+preferred[2*size:2*(size+len(negative))]+q
    if projected not in {value for value,_ in readings.get(word,())}:return preferred,False
    return projected,projected!=preferred


def observe_runs(runs, project, resolve, family_observer=None):
    """No bridging or artificial sentence boundaries across unresolved tokens."""
    for tokens, starts, ends in runs:
        words=[token[0] for token in tokens]
        try:
            projected=project(''.join(words))
        except ValueError:
            projected=None
        offset=0;previous=None;resolved=[]
        for index,word in enumerate(words):
            preferred=projected[2*offset:2*(offset+len(word))] if projected is not None else None
            offset+=len(word)
            q,method=resolve(word,preferred)
            resolved.append(q)
            if q is None:
                previous=None
                yield None,word,method
                continue
            if previous is not None:
                a,qa=previous
                yield (a,word,qa,q),None,method
            elif index==0 and starts:
                yield ('',word,'!',q),None,method
            previous=word,q
        if previous is not None and ends:
            a,qa=previous
            yield (a,'',qa,'$'),None,'sentence-end'
        if family_observer is not None:family_observer(words,resolved,starts,ends)


def collect(env, readings, geographic):
    """One paired projection per occurrence; alternatives need another occurrence.

    Counted sources already carry frozen paired readings. AI observations use
    the rebuilt source lexicon, before training-word Cartesian alternatives.
    A source pair with one possible endpoint reading needs no disambiguation.
    """
    allowed=defaultdict(set);counts=Counter();examples={};methods=Counter()
    deferred=Counter();deferred_examples={};seen=set()
    articles=getattr(env,'training_articles',[]);families=None
    if articles:
        reference=getattr(env,'bigram_reading_reference',None)
        if reference is None:
            raise ValueError('Bigram context readings require the pre-expansion source lexicon')
        lex=Lexicon(reference,
                    reading_frequencies=(env.generated_reading_frequencies
                        if env.generated_reading_frequency_count else None),
                    overrides=env.path(env.config['raw_lexicon']['reading_overrides']))
        vocabulary={w:dict(values) for w,values in lex.words.items()}
        exact=local_sources(env)
        resolver=ReadingResolver(vocabulary,
            ReadingPolicy(env.rules['training_readings'],geographic),exact,
            env.rules['unigram']['training']['maximum_path_options'])
        if env.rules.get('bigram_readings',{}).get('schema')==2:
            from .reading_families import ReadingFamilies
            families=ReadingFamilies(lex,exact,env.rules.get('aliases',{}),
                                     env.rules['bigram_readings'],env.rules['training_readings'])

        @lru_cache(maxsize=20000)
        def project(text):
            return ''.join(piece['query'] for piece in lex.segment(text))

        def resolve(word,preferred):
            # If projection fails, do not guess a multi-reading word or join
            # across it. A unique, already typeable reading is unambiguous.
            if preferred is None:
                options=readings.get(word,())
                return (options[0][0],'unique-input-reading') if len(options)==1 else (None,'unprojectable-context')
            preferred,framed=frame_projection(word,preferred,lex.words,exact,readings,
                                              env.rules.get('bigram_readings',{}))
            q,method,_=resolver.resolve(word,preferred)
            if q not in {value for value,_ in readings.get(word,())}:
                return None,'context-reading-not-in-unigram'
            return q,('source-supported-reduplicative-frame' if framed else method)

        for index,article in enumerate(articles,1):
            for line_number,line in enumerate(article['cut'].splitlines(),1):
                if not line.strip() or line.lstrip().startswith('#'):continue
                runs,names=parse_cut(line);signature=canonical(line),tuple(names)
                if signature in seen:continue
                seen.add(signature)
                observer=(lambda words,queries,starts,ends:families.observe_tokens(
                    words,queries,starts,ends,(article['id'],line_number))) if families is not None else None
                for edge,word,method in observe_runs(runs,project,resolve,observer):
                    if edge is None:
                        deferred[word,method]+=1
                        deferred_examples.setdefault((word,method),(article['id'],line_number))
                        continue
                    a,b,qa,qb=edge;key=a,b,qa,qb
                    allowed[a,b].add((qa,qb));counts[key]+=1;methods[method]+=1
                    examples.setdefault(key,(article['id'],line_number))
            if index%100==0 or index==len(articles):
                env.log.progress('observe paired Bigram readings',index,len(articles))
    statistics=getattr(env,'source_statistics',None)
    if statistics is not None:
        for pair,options in statistics.reading_pairs.items():
            allowed[pair].update(options)
            if families is not None:
                for qa,qb in options:
                    families.observe_counted_pair(*pair,qa,qb,statistics.reading_pairs)
    path=env.output/'sources/bigram-context-evidence.tsv';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',newline='') as stream:
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        writer.writerow(['previous','current','qstring','ai_observations','example_article','example_line','counted_source_observation'])
        for (a,b),options in sorted(allowed.items()):
            for qa,qb in sorted(options):
                key=a,b,qa,qb;sample=examples.get(key,('',0))
                counted=bool(statistics is not None and (qa,qb) in statistics.reading_pairs.get((a,b),set()))
                writer.writerow([a,b,qa+' '+qb,counts[key],*sample,counted])
    env.write_json('sources/bigram-context-deferred.json',[
        {'word':word,'reason':reason,'observations':n,'example':deferred_examples[word,reason]}
        for (word,reason),n in sorted(deferred.items())])
    summary={'policy':'observed-paired-context-v1','source_lexicon':str(getattr(env,'bigram_reading_reference','')),
             'unique_lines':len(seen),'observed_text_pairs':len(allowed),
             'observed_reading_pairs':sum(map(len,allowed.values())),
             'ai_edge_observations':sum(counts.values()),'methods':dict(methods),
             'deferred_token_observations':sum(deferred.values()),'deferred_word_reasons':len(deferred)}
    if families is not None:
        summary['policy']=env.rules['bigram_readings']['policy']
        summary['input_families']=families.write(env)
    env.bigram_reading_families=families
    env.write_json('sources/bigram-context-summary.json',summary)
    return allowed,summary


def reviewed_readings(env):
    """Retain existing explicit correction preconditions, never add new patches."""
    result=defaultdict(set)
    for row in getattr(env,'correction_rules',[]):
        if row['phase']=='pre-training' or row['action'] not in ('set-bigram','remove-bigram'):continue
        qa,qb=row['qstring'].split(' ')
        result[row['previous'],row['current']].add((qa,qb))
    return result


def restrict(env):
    """Constrain conditional readings after Unigram generation, before pruning.

    Generation still sees its original scoring model. This stage only deletes
    Bigram rows and proves every Unigram and auxiliary table is unchanged.
    """
    policy=env.rules.get('bigram_readings')
    if policy is not None:
        from .reading_families import validate_policy
        validate_policy(policy,env.rules['training_readings'])
    geo=env.rules['geography'];full=re.compile(geo['full_pattern'])
    suffix=re.compile(geo['suffix_pattern'])
    def geographic(word):
        return word in geo['names'] or bool(full.fullmatch(word)) or (
            len(word)>=geo['minimum_suffix_length'] and bool(suffix.search(word)))
    readings=getattr(env,'bigram_endpoint_readings',None)
    if readings is None:raise ValueError('Missing original Bigram endpoint readings')
    observed,summary=collect(env,readings,geographic);reviewed=reviewed_readings(env)
    families=getattr(env,'bigram_reading_families',None)
    target=env.stage_file('bigram-context.db');env.copy_current(target)
    counts=Counter();removed=set();all_pairs=set();kept_pairs=set();supported_pairs=set()
    audit_path=env.output/'sources/bigram-reading-suppressed.tsv'
    audit_path.parent.mkdir(parents=True,exist_ok=True)
    with audit_path.open('x',newline='') as stream,connect(target,env.log,write=True) as db:
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        writer.writerow(['rowid','previous','current','qstring','reason'])
        # Absence of a projection is not proof that a text pair is meaningless.
        # Delete alternatives only where a usable paired reading survives.
        for q,a,b in db.execute('SELECT qstring,previous,current FROM bigrams'):
            pair=tuple(q.split(' '));key=a,b
            left=readings.get(a,()) if a else [('!',1)]
            right=readings.get(b,()) if b else [('$',1)]
            if (len(left)==len(right)==1 or pair in observed.get(key,set()) or pair in reviewed.get(key,set())
                    or (families is not None and families.matches(a,b,*pair))):
                supported_pairs.add(key)
        for rowid,q,a,b in db.execute('SELECT rowid,qstring,previous,current FROM bigrams ORDER BY rowid'):
            pair=tuple(q.split(' '));key=a,b;all_pairs.add(key)
            left=readings.get(a,()) if a else [('!',1)]
            right=readings.get(b,()) if b else [('$',1)]
            if len(left)==len(right)==1:counts['unambiguous_rows']+=1
            elif pair in observed.get(key,set()):counts['context_observed_rows']+=1
            elif pair in reviewed.get(key,set()):counts['existing_reviewed_rows']+=1
            elif families is not None and families.matches(a,b,*pair):counts['same_sense_input_family_rows']+=1
            elif key not in supported_pairs:counts['unresolved_preserved_rows']+=1
            else:
                writer.writerow([rowid,a,b,q,'no-paired-context-evidence'])
                removed.add(rowid);continue
            kept_pairs.add(key)
        db.executemany('DELETE FROM bigrams WHERE rowid=?',((rowid,) for rowid in sorted(removed)))
    if fingerprint(env.current,removed)!=fingerprint(target):
        raise ValueError('Context reading gate changed preserved data')
    env.current=target
    result={'before_rows':sum(counts.values())+len(removed),'removed_rows':len(removed),
            'remaining_rows':sum(counts.values()),'retained_by_reason':dict(counts),
            'text_pairs_without_retained_reading':len(all_pairs-kept_pairs),
            'unresolved_preserved_text_pairs':len(all_pairs-supported_pairs),
            'unigrams_and_other_tables_unchanged':True,'context_readings':summary}
    env.write_json('sources/bigram-reading-gate.json',result)
    env.write_json('sources/bigram-reading-unresolved-pairs.json',sorted(all_pairs-supported_pairs))
    return result
