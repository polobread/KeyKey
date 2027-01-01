"""Recompute training vocabulary and reviewed lexical readings from article tokens."""
from collections import Counter,defaultdict
from functools import lru_cache
from itertools import product
import csv,glob,math,re
from pathlib import Path
from .corpus import parse_cut,canonical,HAN
from .database import connect
from .readings import query_for_reading,reading,Lexicon
from .reading_policy import ReadingPolicy
from .reading_paths import valid_paths
from .raw_lexicon import generated_roster

def qstring(sound):return ''.join(query_for_reading(s) for s in sound.split())

def evidence(env):
    seen=set();counts=Counter();documents=Counter();names=set();runs=[];examples={}
    for article in env.training_articles:
        here=set()
        for number,line in enumerate(article['cut'].splitlines(),1):
            if not line.strip() or line.lstrip().startswith('#'):continue
            sequences,marked=parse_cut(line);names.update(name for _,_,name in marked)
            signature=canonical(line),tuple(marked)
            if signature in seen:continue
            seen.add(signature)
            for tokens,*_ in sequences:
                words=[word for word,_,_ in tokens];counts.update(words);here.update(words)
                runs.append((article['id'],number,words))
                for word in words:examples.setdefault(word,(article['id'],number))
        documents.update(here)
    from .corpus_statistics import configured
    statistics=configured(env)
    if statistics is not None:
        counts.update(statistics.ordinary_counts);documents.update(statistics.ordinary_documents)
        for word in statistics.ordinary_counts:examples.setdefault(word,(statistics.metadata["source_id"],0))
    return counts,documents,names,runs,examples

def local_sources(env):
    exact=defaultdict(dict);cfg=env.config['raw_lexicon']
    for number,line in enumerate(env.path(cfg['mappings']).read_text().splitlines(),1):
        fields=line.split()
        if not fields or len(fields)-1!=len(fields[0]) or not HAN.fullmatch(fields[0]):continue
        try:q=qstring(' '.join(fields[1:]))
        except ValueError:continue
        exact[fields[0]][q]='mcp-mapping:'+str(number)
    for spec in env.config['lexicon_sources']:
        for path in sorted(map(Path,glob.glob(env.resolve_string(spec.get('glob',spec.get('path','')))))):
            if path.name.startswith(('phrase.people-','phrase.anime','phrase.given-names')):continue
            with path.open(encoding='utf-8-sig') as f:
                for number,row in enumerate(csv.DictReader(f,delimiter='\t'),2):
                    word,sound,category=row['詞'],row['注音'],row['分類']
                    if category.startswith('人名') or not HAN.fullmatch(word) or len(sound.split())!=len(word):continue
                    try:q=qstring(sound)
                    except ValueError:continue
                    exact[word][q]=str(path)+':'+str(number)
    with env.path(cfg['reading_overrides']).open() as f:
        for row in csv.DictReader(f,delimiter='\t'):
            exact[row['詞']][qstring(row['注音'])]='reviewed-reading-override'
    return exact

def vocabulary(rows):
    result=defaultdict(dict)
    for q,w,p,b in rows:
        if w and len(q)==2*len(w):result[w][q]=p
    return result

def minimal_paths(word,vocab,limit):
    layers=[None]*(len(word)+1);layers[0]=(0,{'':()})
    for end in range(1,len(word)+1):
        best=len(word)+1;options={}
        for start in range(end):
            link=layers[start];part=word[start:end]
            if link is None or part not in vocab:continue
            length,previous=link
            if length+1>best:continue
            if length+1<best:best=length+1;options={}
            for left,pieces in previous.items():
                for right in sorted(vocab[part]):
                    if len(options)>=limit:break
                    options.setdefault(left+right,(*pieces,part))
                if len(options)>=limit:break
        if options:layers[end]=(best,options)
    return layers[-1] or (0,{})

def build(env):
    policy=env.rules['unigram'];rules=policy['training'];review=env.rules['training_readings']
    geo=env.rules['geography'];full=re.compile(geo['full_pattern']);suffix=re.compile(geo['suffix_pattern'])
    def geographic(w):return w in geo['names'] or bool(full.fullmatch(w)) or (len(w)>=geo['minimum_suffix_length'] and bool(suffix.search(w)))
    sense=ReadingPolicy(review,geographic)
    counts,docs,names,runs,examples=evidence(env);exact=local_sources(env)
    with connect(env.current,env.log) as db:initial=db.execute('SELECT * FROM unigrams ORDER BY rowid').fetchall()
    vocab=vocabulary(initial);peers={}
    for q,w,p,b in initial:peers[q]=max(peers.get(q,-math.inf),p)
    blocked=env.blocked_training_words|names
    output=env.stage_file('training-vocabulary.db');env.copy_current(output);audit=[];deferred=[]
    total=env.unigram_total_count
    with connect(output,env.log,write=True) as db:
        # Reviewed variants and entry support are derived from their original
        # word/reading/count, not imported as fixed scored model rows.
        for row in policy['variants']:
            if row['word'] in vocab:continue
            candidates=[(q,p) for q,p in vocab.get(row['source_word'],{}).items()
                        if row['reading_contains'] in [reading(q[i:i+2]) for i in range(0,len(q),2)]]
            if not candidates:raise ValueError('Missing written-variant source: '+row['source_word'])
            q,p=max(candidates,key=lambda item:item[1]);p+=row['log10_shift']
            if (q,row['word']) in env.post_reserved_keys:
                deferred.append({'word':row['word'],'query':q,'reason':'reserved-post-training-reading'});continue
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,row['word'],p));vocab[row['word']][q]=p
            peers[q]=max(peers.get(q,-math.inf),p)
            audit.append({'word':row['word'],'query':q,'probability':p,'phase':'written-variant','reason':row['reason'],'source_word':row['source_word']})
        for row in review['single_reading_support']:
            q=qstring(row['reading']);p=math.log10(row['target_count']/total)
            if (q,row['word']) in env.post_reserved_keys:
                deferred.append({'word':row['word'],'query':q,'reason':'reserved-post-training-reading'});continue
            old=db.execute('SELECT rowid FROM unigrams WHERE qstring=? AND current=?',(q,row['word'])).fetchall()
            if len(old)>1:raise ValueError('Duplicate single reading support')
            if old:db.execute('UPDATE unigrams SET probability=? WHERE rowid=?',(p,old[0][0]))
            else:db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,row['word'],p))
            vocab[row['word']][q]=p;peers[q]=max(peers.get(q,-math.inf),p)
            audit.append({'word':row['word'],'query':q,'probability':p,'phase':'single-reading-support','reason':row['reason']})
        for row in policy.get('derived_words',[]):
            if row['word'] in vocab:continue
            q=qstring(row['reading']);p=math.log10(row['target_count']/total)
            if (q,row['word']) in env.post_reserved_keys:
                deferred.append({'word':row['word'],'query':q,'reason':'reserved-post-training-reading'});continue
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,row['word'],p));vocab[row['word']][q]=p;peers[q]=max(peers.get(q,-math.inf),p)
            audit.append({'word':row['word'],'query':q,'probability':p,'phase':'reviewed-source-derivation','reason':row['reason']})
    selectable={q for w,values in vocab.items() if len(w)==1 for q in values}
    trusted={w:{q:source for q,source in values.items() if (q,w) not in env.post_reserved_keys and all(q[i:i+2] in selectable for i in range(0,len(q),2))} for w,values in exact.items()}
    # Corpus observations are checked candidates, never trusted exact overrides.
    from .corpus_statistics import configured
    statistics=configured(env)
    if statistics is not None:
        for word,queries in statistics.ordinary_readings.items():
            for q in queries:
                if (q,word) in env.post_reserved_keys or not all(q[i:i+2] in selectable for i in range(0,len(q),2)):continue
                reasons=sense.reasons(q,word,exact)
                if reasons:
                    deferred.append({'word':word,'query':q,'reason':'rejected-corpus-observation','details':reasons})
                else:trusted.setdefault(word,{})[q]='sense-checked-corpus-observation'
    function=re.compile(rules['function_pattern'])
    def frequency(word):return min(rules['maximum_equivalent_count'],max(rules['minimum_equivalent_count'],docs[word]**rules['document_exponent']))
    def score(word,q,current_peers):return min(math.log10(frequency(word)/total),current_peers.get(q,math.inf)-rules['homophone_gap'])
    first={}
    for word in sorted(set(counts)-set(vocab),key=lambda w:(-docs[w],-counts[w],w)):
        if not 2<=len(word)<=policy['maximum_phrase_characters'] or word in blocked or geographic(word):continue
        if any(c in env.rules['pruning']['numeric_characters'] for c in word):continue
        options=trusted.get(word,{})
        if not options:
            if docs[word]<2 or function.search(word):continue
            chars=[sorted(vocab.get(c,{})) for c in word]
            if any(len(c)!=1 for c in chars):continue
            options={''.join(c[0] for c in chars):'unique-existing-character-readings'}
        for q,source in sorted(options.items()):
            if (q,word) not in env.post_reserved_keys:first[q,word]=(score(word,q,peers),source)
            else:deferred.append({'word':word,'query':q,'reason':'reserved-post-training-reading'})
    with connect(output,env.log,write=True) as db:
        for (q,w),(p,source) in sorted(first.items()):
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,w,p));vocab[w][q]=p
            audit.append({'word':w,'query':q,'probability':p,'phase':'supported-source-token','source':source,'documents':docs[w],'example':examples[w]})
    protected=set(vocab);base_vocab={w:dict(v) for w,v in vocab.items()}
    peers={}
    for values in vocab.values():
        for q,p in values.items():peers[q]=max(peers.get(q,-math.inf),p)
    # A complete numeric/date format remains handled by shared rules.
    numeric='零〇○一二兩三四五六七八九十百千萬億兆廿卅壹貳參肆伍陸柒捌玖拾佰仟'
    num='['+numeric+']+'
    units='(?:'+'|'.join(re.escape(s) for s in sorted(env.rules['numbers']['units'],key=lambda w:(-len(w),w)))+')'
    number_format=re.compile('^[第這那哪每各約共]?(?:'+num+'(?:(?:到|至)'+num+')?|半)(?:'+units+')?$')
    date_format=re.compile('^(?:'+num+'(?:年|月|日|號|點|時|分|秒))(?:'+num+'(?:月|日|號|點|時|分|秒)|半)+$')
    available=[];pending=set();selected={};methods={}
    for word in sorted(set(counts)-set(vocab),key=lambda w:(-docs[w],-counts[w],w)):
        if word in blocked or geographic(word) or word in review['defer'] or number_format.fullmatch(word) or date_format.fullmatch(word):
            deferred.append({'word':word,'reason':'name/geography/numeric/reviewed-defer'});continue
        if trusted.get(word):
            selected[word]=[(q,'exact-source-reading',source) for q,source in sorted(trusted[word].items())]
        else:
            _,paths=minimal_paths(word,base_vocab,rules['maximum_path_options'])
            if len(paths)==1:
                q,parts=next(iter(paths.items()));selected[word]=[(q,'unique-lexical-components','／'.join(parts))]
            elif paths:pending.add(word)
            else:deferred.append({'word':word,'reason':'no-readable-source-path'})
        available.append(word)
    env.log.emit('TRAINING VOCAB context targets='+str(len(pending)))
    lex=Lexicon(output,reading_frequencies=env.generated_reading_frequencies if env.generated_reading_frequency_count else None,overrides=env.path(env.config['raw_lexicon']['reading_overrides']))
    @lru_cache(maxsize=20000)
    def segment(text):
        try:
            pieces=lex.segment(text)
            return ''.join(p['query'] for p in pieces),pieces
        except ValueError:return None
    def compatible(word,q):
        return len(q)==2*len(word) and all(q[2*i:2*i+2] in base_vocab.get(c,{}) for i,c in enumerate(word))
    contexts=defaultdict(Counter);context_docs=defaultdict(lambda:defaultdict(set));anchors=defaultdict(Counter);samples={}
    for index,(article,line,words) in enumerate(runs,1):
        for at,word in enumerate(words):
            if word not in pending:continue
            for span in rules['context_spans']:
                preceding=''.join(words[max(0,at-span):at]);following=''.join(words[at+1:at+span+1])
                result=segment(preceding+word+following)
                if result is None:continue
                q,pieces=result;left=len(preceding);right=left+len(word);chosen=q[2*left:2*right]
                if not compatible(word,chosen):continue
                anchored=any(p['length']>1 and p['start']<right and p['start']+p['length']>left for p in pieces)
                contexts[word][chosen]+=1;context_docs[word][chosen].add(article);anchors[word][chosen]+=anchored
                samples.setdefault((word,chosen),(article,line,preceding+word+following));break
        if index%10000==0:env.log.progress('context reading evidence',index,len(runs))
    for word in available:
        if word in review['direct']:
            item=review['direct'][word];q=qstring(item['reading'])
            if not compatible(word,q):raise ValueError('Reviewed direct reading lost a source component: '+word)
            selected[word]=[(q,'reviewed-direct',item['reason'])]
        elif word in pending:
            choices=sorted(contexts[word],key=lambda q:(-len(context_docs[word][q]),-anchors[word][q],-contexts[word][q],q))
            if choices:
                main=choices[0];selected[word]=[(main,'context-source-evidence',samples[word,main])]
                for q in choices[1:]:
                    support=len(context_docs[word][q])
                    if support>=rules['alternative_minimum_documents'] and anchors[word][q]>=rules['alternative_minimum_anchors'] and support>=rules['alternative_support_ratio']*len(context_docs[word][main]):
                        selected[word].append((q,'cross-document-alternative',samples[word,q]))
            else:
                result=segment(word)
                if result and compatible(word,result[0]):selected[word]=[(result[0],'source-component-fallback',word)]
        if word in review['place_nouns'] and word in selected:
            revised=[]
            for q,method,source in selected[word]:
                if q.endswith(qstring('ㄔㄨˇ')):q=q[:-2]+qstring('ㄔㄨˋ');method='reviewed-place-noun'
                revised.append((q,method,source))
            selected[word]=list({q:(q,method,source) for q,method,source in reversed(revised)}.values())
    early_rejected=[]
    for word in available:
        choices=[]
        for q,method,source in selected.get(word,[]):
            reasons=sense.reasons(q,word,exact)
            if reasons:early_rejected.append({'word':word,'query':q,'reasons':reasons,'phase':'before-component-selection'})
            else:choices.append((q,method,source))
        if not choices:
            # A newly available but unsuitable long component must not erase a
            # readable word. Search shorter valid components after sense checks.
            choices=[(q,'sense-checked-component-fallback','／'.join(parts))
                     for q,parts,_ in valid_paths(word,base_vocab,sense,exact,rules['maximum_path_options'])]
        if choices:selected[word]=choices
        else:selected.pop(word,None)
    for word in available:
        if word not in selected:deferred.append({'word':word,'reason':'unresolved-context-reading','documents':docs[word]})
    additions={}
    for word,choices in selected.items():
        for q,method,source in choices:
            if not compatible(word,q):raise ValueError('Training reading has no selectable character endpoint: '+word)
            if (q,word) in env.post_reserved_keys:
                deferred.append({'word':word,'query':q,'reason':'reserved-post-training-reading'});continue
            additions[q,word]=score(word,q,peers);methods[q,word]=(method,source)
    # Expand only readings of the reviewed lexical components, never the full
    # Cartesian product of every character pronunciation.
    expanded={}
    component_peers=dict(peers)
    for (q,w),p in additions.items():component_peers[q]=max(component_peers.get(q,-math.inf),p)
    word_scores=defaultdict(list)
    for (q,w),p in additions.items():word_scores[w].append(p)
    for word in sorted(selected):
        if not word_scores[word]:continue
        paths=set()
        for q,_,_ in selected[word]:
            best={0:()}
            for end in range(1,len(word)+1):
                candidates=[(*parts,word[start:end]) for start,parts in list(best.items())
                            if q[2*start:2*end] in base_vocab.get(word[start:end],{})]
                if candidates:best[end]=min(candidates,key=lambda p:(len(p),tuple(-len(part) for part in p),p))
            if len(word) in best:paths.add(best[len(word)])
        for parts in sorted(paths):
            for readings in product(*(sorted(base_vocab[part]) for part in parts)):
                q=''.join(readings)
                if (q,word) not in additions and (q,word) not in env.post_reserved_keys:
                    expanded.setdefault((q,word),(min(max(word_scores[word]),component_peers.get(q,math.inf)-rules['homophone_gap']),'／'.join(parts)))
    removed=list(early_rejected)
    for key in list(additions):
        q,w=key;reasons=sense.reasons(q,w,exact)
        if reasons:removed.append({'word':w,'query':q,'reasons':reasons});del additions[key]
    for (q,w),(p,source) in expanded.items():
        reasons=sense.reasons(q,w,exact)
        if reasons:removed.append({'word':w,'query':q,'reasons':reasons})
        else:additions[q,w]=p;methods[q,w]=('reviewed-lexical-expansion',source)
    with connect(output,env.log,write=True) as db:
        for (q,w),p in sorted(additions.items()):
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,w,p))
            method,source=methods[q,w];audit.append({'word':w,'query':q,'probability':p,'phase':method,'source':source,'documents':docs[w],'example':examples[w]})
        for row in review['word_readings']:
            w=row['word'];q=qstring(row['reading'])
            if (q,w) in env.post_reserved_keys:continue
            old=db.execute('SELECT MAX(probability) FROM unigrams WHERE current=?',(w,)).fetchone()[0]
            if old is None:deferred.append({'word':w,'query':q,'reason':'reviewed-reading-word-not-yet-present'});continue
            if not db.execute('SELECT 1 FROM unigrams WHERE qstring=? AND current=?',(q,w)).fetchone():
                db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,w,old));audit.append({'word':w,'query':q,'probability':old,'phase':'reviewed-word-reading','reason':row['reason']})
    with connect(output,env.log) as db:
        after_keys={(q,w) for q,w in db.execute('SELECT qstring,current FROM unigrams')}
    initial_keys={(q,w) for q,w,p,b in initial}
    leaked=(after_keys-initial_keys)&env.post_reserved_keys
    if leaked:raise ValueError('Post-training reading leaked into training vocabulary: '+repr(sorted(leaked)))
    env.write_json('sources/training-phase-audit.json',{'new_post_training_keys':len(leaked),'reserved_keys':len(env.post_reserved_keys),'preserved_initial_keys':len(initial_keys)})
    env.current=output
    env.write_json('sources/training-unigrams.json',audit);env.write_json('sources/training-readings-rejected.json',removed);env.write_json('sources/training-words-deferred.json',deferred)
    roster=generated_roster(env,output,'training-unigrams.tsv.gz')
    return {'first_pass_rows':len(first),'context_candidates':len(pending),'inferred_rows':len(additions),'expanded_rows_examined':len(expanded),'rejected_readings':len(removed),'deferred_words':len(deferred),'roster':roster}
