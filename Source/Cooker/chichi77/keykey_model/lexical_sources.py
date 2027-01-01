"""Source search/classification planning and reviewed pre/post-training supplements."""
import csv,glob,json,math,re
from pathlib import Path
from .database import connect,copy_database
from .raw_lexicon import replace_unigrams,generated_roster,write_tsv
from .readings import query_for_reading
from .segmentation import DatabaseLexicon
from .collisions import CollisionIndex
from . import phrase_supplements,reviewed_weights

def query(sound):return ''.join(query_for_reading(s) for s in sound.split())

def source_plan(env,dbpath,total):
    cfg=env.config['raw_lexicon'];policy=env.rules['lexicon'];model=env.raw_model
    paths=[p for spec in env.config['lexicon_sources'] for p in sorted(map(Path,glob.glob(env.resolve_string(spec.get('glob',spec.get('path',''))))))]
    overrides={}
    with env.path(env.config['lexicon_overrides']).open() as f:
        for row in csv.DictReader(f,delimiter='\t'):
            if row['source_word'] in overrides or not row['reason']:raise ValueError('Invalid collection alias')
            overrides[row['source_word']]=row
    requested={p.resolve():spec.get('phase','auto') for spec in env.config['lexicon_sources'] for p in map(Path,glob.glob(env.resolve_string(spec.get('glob',spec.get('path','')))))}
    records=[];people=set();anime=set()
    for path in paths:
        with path.open(encoding='utf-8-sig') as f:
            for number,row in enumerate(csv.DictReader(f,delimiter='\t'),2):
                word=row.get('詞',row.get('word'));sound=row.get('注音',row.get('reading'));category=row.get('分類','')
                if word in overrides:word,sound=overrides[word]['word'],overrides[word]['reading']
                if not word or not sound:raise ValueError('Missing source word/reading: '+str(path))
                item={'word':word,'reading':sound,'source_count':float(row.get('詞頻',row.get('來源詞頻',row.get('count',0)))),'category':category,'file':str(path),'line':number,'requested_phase':requested[path.resolve()]}
                records.append(item)
                if path.name.startswith('phrase.people-') or category.startswith('人名'):people.add(word)
                if path.name=='phrase.anime.tsv' or category=='動漫':anime.add(word)
    phrase_path=env.path(cfg['phrase_supplement'])
    phrases=phrase_supplements.load(phrase_path,total,phrase_supplements.POST_TRAINING)
    post_reserved={entry['word'] for entry,*_ in phrases if entry.get('action')!='reweight'}
    env.post_reserved_keys={(q,entry['word']) for entry,_,q,_ in phrases if entry.get('action')!='reweight'}
    from .corrections import load_rules
    corrections=getattr(env,'correction_rules',None)
    if corrections is None:corrections=load_rules(env.rule_paths.get('corrections'))
    correction_reserved={r['current'] for r in corrections if r['action']=='add-unigram'}
    env.blocked_training_words=people|anime|correction_reserved
    collision=CollisionIndex(env.path(cfg['counts']),env.path(cfg['mappings']))
    with connect(dbpath,env.log) as db:existing={w for w, in db.execute('SELECT current FROM unigrams')}
    selected=set(existing);ordinary=[];pending=[];audit=[]
    def classify(row,target):
        word=row['word'];q=query(row['reading']);conflicts=collision.ranking_conflicts(word,row['reading'])
        low=word in anime or bool(conflicts)
        required='post-training' if word in people or low else 'pre-training'
        phase=row.get('requested_phase','auto')
        if phase=='auto':phase=required
        if phase not in ('pre-training','post-training'):raise ValueError('Unknown source phase: '+phase)
        if required=='post-training' and phase!='post-training':raise ValueError('Names/anime/collision words cannot participate in training: '+word)
        cap=policy['low_rank_maximum_count'] if low else policy['people_maximum_count'] if word in people else target
        entry={**row,'query':q,'target_count':min(target,cap),'low':low,'phase':phase,'conflicts':conflicts}
        (pending if phase=='post-training' else ordinary).append(entry)
        if phase=='post-training':env.blocked_training_words.add(word)
        selected.add(word);audit.append({**entry,'status':'pending-post-training' if phase=='post-training' else 'ordinary'})
        return entry
    mappings={}
    for line in env.path(cfg['mappings']).read_text().splitlines():
        parts=line.split()
        if not parts or len(parts)-1!=len(parts[0]):continue
        try:query(' '.join(parts[1:]))
        except ValueError:continue
        mappings.setdefault(parts[0],' '.join(parts[1:]))
    search_overrides={}
    with env.path(cfg['search_overrides']).open() as f:
        for row in csv.DictReader(f,delimiter='\t'):
            if row['word'] in search_overrides or not row['reason']:raise ValueError('Invalid search reading override')
            search_overrides[row['word']]=row['reading']
    lexicon=DatabaseLexicon(dbpath,set())
    texts=[re.sub(r'[〖〗⟦⟧]','',r['text']) for _,records_ in env.training_groups for r in records_]
    search_seen=set()
    # The base project supplements outrank search additions, including source-only readings.
    base_words=set(model.queries)
    for number,line in enumerate(env.path(cfg['search_source']).read_text().splitlines(),1):
        word=line.strip()
        if not word or word.startswith('#'):continue
        if word in search_seen or word in base_words:
            audit.append({'word':word,'file':str(env.path(cfg['search_source'])),'line':number,'status':'duplicate-search' if word in search_seen else 'existing-search'});continue
        search_seen.add(word)
        if word in correction_reserved:
            audit.append({'word':word,'status':'reserved-reviewed-correction'});continue
        if not 1<=len(word)<=policy['maximum_source_characters']:raise ValueError('Unsupported search word: '+word)
        if word in search_overrides:sound=search_overrides[word];method='search-override'
        elif word in mappings:sound=mappings[word];method='mcp-mapping'
        else:
            tokens=lexicon.segment(word)
            from .readings import reading
            sound=' '.join(reading(t.query[i:i+2]) for t in tokens for i in range(0,len(t.query),2));method='source-bootstrap-segmentation'
        if (query(sound),word) in env.post_reserved_keys:
            audit.append({'word':word,'reading':sound,'status':'reserved-post-training-reading'});continue
        occurrences=sum(text.count(word) for text in texts)
        statistics=getattr(env,"source_statistics",None)
        if statistics is not None:occurrences+=statistics.ordinary_counts[word]
        row={'word':word,'reading':sound,'source_count':occurrences,'category':'search','file':str(env.path(cfg['search_source'])),'line':number,'reading_method':method}
        classify(row,min(100,max(1,occurrences)))
    # Review pre-training phrase floors against the initial source-only bootstrap
    # plus ordinary search words, before classification words are introduced.
    with connect(dbpath,env.log,write=True) as db:
        for row in ordinary:
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(row['query'],row['word'],math.log10(row['target_count']/total)))
        pre=phrase_supplements.apply(db,phrase_path,total)
    for row in pre:
        if row['status']=='inserted':
            item={'word':row['word'],'reading':row['reading'],'query':query(row['reading']),'target_count':float(row['target_count']),'file':str(phrase_path),'line':0,'phase':'pre-training','category':'reviewed-phrase'}
            ordinary.append(item);selected.add(row['word'])
    for row in records:
        word=row['word'];path=Path(row['file'])
        if word in selected or word in collision.words:
            audit.append({**row,'status':'existing-text-preserved'});continue
        if word in correction_reserved:
            audit.append({**row,'status':'reserved-reviewed-correction'});continue
        if len(word)<policy['minimum_source_characters']:
            audit.append({**row,'status':'single-character-source-only'});continue
        if len(word)>policy['maximum_source_characters'] or len(row['reading'].split())!=len(word) or not math.isfinite(row['source_count']) or row['source_count']<=0:
            raise ValueError('Invalid classification row: '+word+' / '+row['file'])
        if (query(row['reading']),word) in env.post_reserved_keys:
            audit.append({**row,'status':'reserved-post-training-reading'});continue
        classify(row,row['source_count'] if path.name in policy['regional_files'] else policy['ordinary_maximum_count'])
    env.pending_lexicon=pending
    env.write_json('lexicon-sources.json',audit)
    return ordinary,pre

def prepare(env):
    model=env.raw_model
    target=env.stage_file('lexicon.db');copy_database(env.seed,target,env.log)
    total,rows=model.scores();replace_unigrams(target,rows,env.log)
    ordinary,pre=source_plan(env,target,total)
    for row in ordinary:model.add(row['word'],row['target_count'],row['query'],{'file':row['file'],'line':row['line'],'kind':row['category']})
    total,rows=model.scores();replace_unigrams(target,rows,env.log)
    env.unigram_total_count=total;env.current=target
    # Existing seven common-word adjustments are relative count replacements,
    # applied once to the freshly estimated rows, never to a prior candidate.
    applied=[]
    with env.path(env.config['raw_lexicon']['common_supplement']).open() as f,connect(target,env.log,write=True) as db:
        for row in csv.DictReader(f,delimiter='\t'):
            word,peer=row['word'],row['competitor'];source=int(row['source_count']);target_count=int(row['target_count']);peer_count=int(row['competitor_count'])
            if model.mcp_counts.get(word)!=source or model.mcp_counts.get(peer)!=peer_count or target_count!=peer_count+1:
                raise ValueError('Stale common-word count adjustment: '+word)
            q=query(row['reading'])
            changed=db.execute('UPDATE unigrams SET probability=probability+? WHERE qstring=? AND current=?',(math.log10(target_count/source),q,word)).rowcount
            if changed!=1:raise ValueError('Missing common-word adjustment endpoint: '+word)
            applied.append(word)
    for row in env.pending_lexicon:row['score']=math.log10(row['target_count']/total)
    env.write_json('sources/unigram-metadata.json',{'unigram_total_count':total,'source_words':len(model.queries),'formula':'log10(word_count/N)+log10(reading_weight)','common_adjustments':applied,'pending_post_training':len(env.pending_lexicon)})
    origins=env.output/'sources/word-sources.jsonl'
    with origins.open('w') as f:
        for word,queries in model.queries.items():
            f.write(json.dumps({'word':word,'count':model.counts[word],'readings':queries,'source':model.origins[word]},ensure_ascii=False)+'\n')
    roster=generated_roster(env,target,'base-unigrams.tsv.gz')
    return {'source_rows':len(rows),'unigram_total_count':total,'ordinary_sources':len(ordinary),'post_training_words':len(env.pending_lexicon),'common_adjustments':len(applied),'roster':roster}

def after_training(env):
    target=env.stage_file('post-training-lexicon.db');env.copy_current(target)
    entries=env.pending_lexicon;applied=[]
    cfg=env.config['raw_lexicon']
    with connect(target,env.log,write=True) as db:
        for row in entries:
            if db.execute('SELECT 1 FROM unigrams WHERE current=?',(row['word'],)).fetchone():raise ValueError('Post-training source was used before training: '+row['word'])
            score=row['score'];minimum=db.execute('SELECT MIN(probability) FROM unigrams WHERE qstring=?',(row['query'],)).fetchone()[0]
            if minimum is not None:score=min(score,minimum-env.rules['lexicon']['homophone_gap'])
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(row['query'],row['word'],score))
            applied.append({**row,'final_probability':score,'training_influence':False})
        weights=reviewed_weights.load(env.path(cfg['reviewed_weights']),env.unigram_total_count)
        if digest_file(env.path(cfg['reviewed_selection']))!=weights['selection_sha256']:raise ValueError('Reviewed weight selections changed')
        reviewed_weights.apply(db,{'unigrams':weights['unigrams'],'bigrams':[]})
        phrases=phrase_supplements.apply(db,env.path(cfg['phrase_supplement']),env.unigram_total_count,stage=phrase_supplements.POST_TRAINING)
    env.current=target;env.write_json('post-training-lexicon.json',applied);env.write_json('sources/post-training-phrases.json',phrases)
    return {'added':len(entries),'training_influence':False,'reviewed_unigram_weights':len(weights['unigrams']),'legacy_baseline_bigram_weights_not_replayed':len(weights['bigrams']),'post_training_phrases':len(phrases)}
def digest_file(path):
    from .logging import digest
    return digest(path)
