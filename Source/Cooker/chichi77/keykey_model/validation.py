"""One shared pronunciation input; fresh native Rust process per article/model."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from dataclasses import asdict
from pathlib import Path
from collections import Counter
import glob,hashlib,json,os,re
from .readings import Lexicon,load_document_with_name_positions
from .replay import evaluate,Policy
from .scoring import character_positions,exclude_position_actions,unfiltered_metrics
from .metrics import comparison,aggregate_character_corrections,load_common_characters,load_ranked_character_words,common_correction_totals,common_corrections_by_character
from .logging import digest

def prepare(env):
    cfg=env.config['validation'];paths=sorted(map(Path,glob.glob(env.resolve_string(cfg['glob']))))
    if len(paths)!=cfg['expected_count'] or len({p.stem for p in paths})!=len(paths):raise ValueError('Invalid validation roster')
    edits=json.loads(env.path(cfg['corrections']).read_text()) if cfg.get('corrections') else []
    by_article={p.stem:p for p in paths};applied=[];prepared=[]
    for edit in edits:
        if edit['article'] not in by_article:raise ValueError('Correction references unknown validation article')
    for source in paths:
        original=source.read_text();text=original;spans=[]
        for row in (e for e in edits if e['article']==source.stem):
            if digest(source)!=row['source_sha256'] or original.count(row['original'])!=1:raise ValueError('Stale validation correction: '+row['id'])
            at=original.index(row['original']);spans.append((at,at+len(row['original']),row))
        spans.sort(key=lambda v:v[0])
        if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):raise ValueError('Overlapping validation corrections')
        for start,end,row in reversed(spans):text=text[:start]+row['suggested']+text[end:];applied.append(row['id'])
        if re.findall(r'〖[^〗]*〗',text)!=re.findall(r'〖[^〗]*〗',original):raise ValueError('Validation name markers changed')
        target=env.output/'validation-corpus'/source.name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
        prepared.append(target)
    env.write_json('validation-corpus/applied.json',applied)
    return prepared

def summarize(env,reports):
    cfg=env.config['validation'];ranked=load_ranked_character_words(env.path(cfg['ranked_characters']))
    groups={'core83':load_common_characters(env.path(cfg['core_characters'])),'basic100':{r['character'] for r in ranked if r['rank']<=100},'general101_1000':{r['character'] for r in ranked if 100<r['rank']<=1000}}
    return {'total_actions':sum(r['total_actions'] for r in reports),'correction_actions':sum(r['correction_actions'] for r in reports),'tiers':{key:{**common_correction_totals(reports,chars),'by_character':common_corrections_by_character(reports,chars)} for key,chars in groups.items()},'character_corrections':aggregate_character_corrections(reports)}

def run(env):
    cfg=env.config['validation'];engine=env.engine.resolve(strict=True)
    env.log.path('READ',engine)
    if cfg.get('engine_sha256') and digest(engine)!=cfg['engine_sha256']:raise ValueError('Unexpected Rust replay engine hash')
    os.environ['GUANYINMA_TYPING_ENGINE']=str(engine)
    frequency_path=getattr(env,'generated_reading_frequencies',env.path(cfg['reading_frequencies']))
    paths=prepare(env);lexicon=Lexicon(env.reference_db,reading_frequencies=frequency_path,overrides=env.path(cfg['reading_overrides']))
    documents=[];masks=[]
    for p in paths:
        doc,names=load_document_with_name_positions(p,lexicon);documents.append(doc);masks.append(names|character_positions(doc,set(cfg['exclude_characters'])))
    policy=Policy(**cfg['policy']);policy.validate();kind='person_name_and_character'
    frozen=[{'id':p.stem,'blocks':doc} for p,doc in zip(paths,documents)]
    frozen_sha=hashlib.sha256(json.dumps(frozen,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    identity={'engine_sha256':digest(engine),'reading_frequencies_sha256':digest(frequency_path),'reading_overrides_sha256':digest(env.path(cfg['reading_overrides'])),'policy':asdict(policy),'reference_sha256':digest(env.reference_db),'frozen_inputs_sha256':frozen_sha,'articles':[{'id':p.stem,'sha256':digest(p)} for p in paths],'excluded_characters':cfg['exclude_characters'],'person_names':'inline markers','evaluator_sha256':digest(Path(__file__).with_name('replay.py'))}
    env.write_json('benchmark/frozen-inputs.json',{'identity':identity,'articles':frozen})
    reports={};summaries={}
    for label,database in [('formal',env.reference_db),('candidate',env.current)]:
        env.log.path('READ',database);result=[None]*len(paths);completed=0
        def one(i):return i,exclude_position_actions(evaluate(documents[i],database,policy),documents[i],masks[i],kind)
        with ThreadPoolExecutor(max_workers=env.jobs) as pool:
            futures=[pool.submit(one,i) for i in range(len(paths))]
            for f in as_completed(futures):
                i,r=f.result();result[i]=r;completed+=1
                if completed%10==0 or completed==len(paths):env.log.progress(label+' replay',completed,len(paths))
        reports[label]=result;summaries[label]=summarize(env,result)
        raw=[unfiltered_metrics(r,kind) for r in result];summaries[label]['unfiltered']=summarize(env,raw)
        env.write_json('benchmark/'+label+'-trace.json',{'identity':{**identity,'database_sha256':digest(database),'version':label},'reports':result})
    delta=comparison(reports['formal'],reports['candidate']);delta['correction_action_delta']=summaries['candidate']['correction_actions']-summaries['formal']['correction_actions']
    delta['articles']=[{'id':p.stem,'before':a['total_actions'],'after':b['total_actions'],'delta':b['total_actions']-a['total_actions']} for p,a,b in zip(paths,reports['formal'],reports['candidate'])]
    delta['tiers']={}
    for key,before in summaries['formal']['tiers'].items():
        after=summaries['candidate']['tiers'][key]
        changes=[{'character':c,'before':n,'after':after['by_character'][c],'delta':after['by_character'][c]-n} for c,n in before['by_character'].items() if after['by_character'][c]!=n]
        delta['tiers'][key]={'before':before['corrected_characters'],'after':after['corrected_characters'],'delta':after['corrected_characters']-before['corrected_characters'],'character_changes':sorted(changes,key=lambda r:(-r['delta'],r['character']))}
    delta['unfiltered']=comparison([unfiltered_metrics(r,kind) for r in reports['formal']],[unfiltered_metrics(r,kind) for r in reports['candidate']])
    result={'baseline':'formal','role':'known regression; isolated build, not adopted','identity':identity,'summaries':summaries,'comparisons':{'candidate':delta},'within_threshold':delta['delta']<=cfg['maximum_regression_actions'],'maximum_regression_actions':cfg['maximum_regression_actions']}
    env.write_json('benchmark/comparison.json',result);env.validation_result=result
    env.log.emit(f'REGRESSION formal={delta["before"]:,} candidate={delta["after"]:,} delta={delta["delta"]:+,}; threshold={cfg["maximum_regression_actions"]}')
    return {k:v for k,v in delta.items() if k not in ['articles','tiers','unfiltered']}

def restore_source_inputs(env):
    """Reuse a source-built candidate's recorded reading fixture, verifying content."""
    if env.current is None or not env.current.is_file():return
    summary_path=env.current.parent/'summary.json'
    if not summary_path.is_file():return
    summary=json.loads(summary_path.read_text())
    source=summary.get('source_build',{}).get('cin_reading_frequencies')
    if not source:return
    if summary.get('sha256')!=digest(env.current):raise ValueError('Candidate no longer matches its source-build summary')
    path=(env.current.parent/source['file']).resolve()
    if not path.is_relative_to(env.current.parent.resolve()):raise ValueError('Source reading fixture escapes candidate directory')
    if not path.is_file() or digest(path)!=source['sha256']:raise ValueError('Source-built reading fixture changed or is missing')
    env.generated_reading_frequencies=path
