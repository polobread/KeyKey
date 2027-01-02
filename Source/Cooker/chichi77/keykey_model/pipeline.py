"""Explicit stage registry and isolated, action-aware run context (MIT)."""
from __future__ import annotations
from pathlib import Path
import importlib,json,re
from .logging import RunLog
from .database import connect,copy_database,validate,fingerprint

REGISTRY={}
def stage(name,requires=()):
    def register(function):
        if name in REGISTRY:raise ValueError('Duplicate stage type: '+name)
        REGISTRY[name]=(tuple(requires),function);return function
    return register

class Context:
    def __init__(self,config,config_path,output,source,engine,jobs,action='all',database=None):
        self.config=config;self.config_path=Path(config_path).resolve();self.output=Path(output).resolve()
        self.cooker=Path(__file__).resolve().parents[1];self.repo=self.cooker.parents[2];self.source=Path(source).resolve()
        self.engine=Path(engine).resolve() if engine else None;self.jobs=jobs;self.action=action
        self.results={};self.index=0;self.stage_id='preflight'
        self.reference_db=self.path(config['reference_database']);self.seed=self.path(config['seed_database'])
        self.rule_paths={k:self.path(v) for k,v in config['rules'].items()};self.rules={}
        self.training_articles=[];self.training_groups=[]
        self.current=Path(database).resolve() if database else None
        self.validation_result=None;self.applied_corrections=set();self.artifacts={}
    def resolve_string(self,value):
        for name,path in [('repo',self.repo),('source',self.source),('cooker',self.cooker)]:
            value=value.replace('$'+'{'+name+'}',str(path))
        if ('$'+'{') in value:raise ValueError('Unknown path variable: '+value)
        path=Path(value)
        return str(path if path.is_absolute() else self.config_path.parent/path)
    def path(self,value):return Path(self.resolve_string(value)).resolve()
    def stage_file(self,name):
        p=self.output/'stages'/f'{self.index:02}-{self.stage_id}'/name;p.parent.mkdir(parents=True,exist_ok=True);return p
    def copy_current(self,path):return copy_database(self.current,path,self.log)
    def write_json(self,name,value):
        path=self.output/name
        if not path.resolve().is_relative_to(self.output):raise ValueError('Output path escapes run directory')
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    def configured_plan(self):
        seen=set();identifiers=set();plan=[]
        for item in self.config['stages']:
            name=item['type'];identifier=item['id']
            if not re.fullmatch('[a-z][a-z0-9_-]*',identifier) or identifier in identifiers:
                raise ValueError('Invalid/duplicate stage ID')
            if name not in REGISTRY:raise ValueError('Unknown stage type: '+name)
            needs,function=REGISTRY[name]
            if not set(needs)<=seen:raise ValueError('Missing/reordered dependencies for '+name+': '+str(needs))
            seen.add(name);identifiers.add(identifier);plan.append((item,function))
        if not plan:raise ValueError('Pipeline must contain at least one stage')
        if any(item['type']=='report' for item,_ in plan[:-1]):raise ValueError('Report must be the final pipeline stage')
        return plan
    def run(self):
        if self.action not in ('all','build','validate','check'):raise ValueError('Unknown action')
        if self.config.get('schema')!=1 or not isinstance(self.jobs,int) or self.jobs<1:
            raise ValueError('Unsupported pipeline config or jobs')
        root=(self.repo/'Installer/local-builds').resolve()
        if self.output==root or not self.output.is_relative_to(root) or self.output.exists():
            raise ValueError('Output must be a fresh directory under Installer/local-builds')
        self.output.mkdir(parents=True,exist_ok=False);self.log=RunLog(self.output);self.log.install()
        try:
            self.log.emit('ACTION '+self.action)
            self.log.path('READ',self.config_path)
            self.log.path('READ',self.cooker/'build.py')
            for path in self.config.get('_config_files',[]):self.log.path('READ',path)
            for name,path in self.rule_paths.items():
                if path.suffix=='.json':self.rules[name]=json.loads(path.read_text())
            self.aliases=self.rules.get('aliases',{})
            for module in self.config.get('plugins',[]):
                if not module.startswith('keykey_model.plugins.'):raise ValueError('Plugin must be under keykey_model.plugins')
                importlib.import_module(module)
            from .corrections import load_rules,check_coverage,verify_applied
            self.correction_rules=load_rules(self.rule_paths.get('corrections'))
            if self.action=='validate':
                plan=[({'id':name,'type':name},REGISTRY[name][1]) for name in ('integrity','validation','report')]
                coverage={'rows':len(self.correction_rules),'application':'not performed by validate'}
            else:
                plan=self.configured_plan()
                coverage=check_coverage(self.correction_rules,plan)
                if self.action=='build':
                    plan=[(item,function) for item,function in plan if item['type'] not in ('validation','report')]
                    plan.append(({'id':'report','type':'report'},report_stage))
            invocation={'action':self.action,'output':str(self.output),'source_root':str(self.source),
                        'engine':str(self.engine) if self.engine else None,'jobs':self.jobs,
                        'database':str(self.current) if self.current else None}
            self.write_json('resolved-config.json',{**self.config,'_invocation':invocation})
            from .preflight import inspect
            checked=inspect(self,plan)
            invocation['engine']=str(self.engine) if self.engine else None
            self.write_json('resolved-config.json',{**self.config,'_invocation':invocation})
            self.write_json('input-checks.json',{**checked,'corrections':coverage})
            self.log.emit('CORRECTION PLAN '+json.dumps(coverage,ensure_ascii=False))
            if self.action=='check':
                result={**checked,'corrections':coverage,'status':'checked; no model built or evaluated'}
                self.write_json('summary.json',result)
                (self.output/'REVIEW.md').write_text('# chichi77 設定檢查\n\n'
                    +f'輸入檔案：{checked["input_files"]:,}；修正規則：{coverage["rows"]}。\n'
                    +'設定與輸入檢查完成；沒有建模、執行評測或修改正式資料。\n')
                self.log.finish('completed-check',{'action':self.action,'checks':result,'adopted':False})
                return result
            for self.index,(item,function) in enumerate(plan,1):
                self.stage_id=item['id'];self.log.stage=self.stage_id
                self.log.emit(f'STAGE {self.index}/{len(plan)} BEGIN type={item["type"]}')
                result=function(self,item.get('options',{}));self.results[self.stage_id]=result
                self.write_json('stages/'+self.stage_id+'.json',result)
                self.log.emit('RESULT '+json.dumps(result,ensure_ascii=False,default=str)[:2000])
                self.log.emit(f'STAGE {self.index}/{len(plan)} END')
            if self.action in ('all','build'):verify_applied(self)
            self.log.finish('completed-isolated',{'action':self.action,'stages':self.results,'adopted':False})
            return self.results
        except BaseException as error:
            import traceback
            self.log.emit(traceback.format_exc())
            for name in ('candidate.db','summary.json','REVIEW.md'):
                path=self.output/name
                if path.exists():path.rename(self.output/('failed-'+name))
            try:self.log.finish('failed',{'action':self.action,'stage':self.stage_id,'error':str(error),'adopted':False})
            except Exception as cleanup:self.log.emit('FAILED to finalize manifest: '+str(cleanup))
            raise

@stage('corpus')
def corpus_stage(env,options):
    from .corpus import load_training,collect
    return {**load_training(env),**collect(env)}

@stage('raw_sources',('corpus',))
def raw_sources_stage(env,options):
    from .raw_lexicon import read_sources
    return read_sources(env)

@stage('lexicon',('raw_sources',))
def lexicon_stage(env,options):
    from .lexical_sources import prepare
    from .corrections import apply
    result=prepare(env)
    result['pre_training_corrections']=apply(env,'pre-training')
    return result

@stage('training_vocabulary',('lexicon',))
def training_vocabulary_stage(env,options):
    from .training_vocabulary import build
    # Freeze the rebuilt source lexicon before generated reading alternatives.
    # This reference selects training pronunciations; it never edits Unigrams.
    env.bigram_reading_reference=env.current
    return build(env)

@stage('bigram',('training_vocabulary',))
def bigram_stage(env,options):
    from .bigram import build
    return build(env)

@stage('corrections',('bigram',))
def correction_stage(env,options):
    from .corrections import apply
    from .lexical_sources import after_training
    sources=after_training(env)
    result=apply(env,options.get('phase','post-training'))
    result['post_training_lexicon']=sources
    from .raw_lexicon import generated_roster
    result['generated_roster']=generated_roster(env,env.current,'unigrams.tsv.gz')
    return result

@stage('generation',('corrections',))
def generation_stage(env,options):
    from .unigram_generation import generate
    result=generate(env,env.current,env.stage_file('unigrams').resolve(),env.rule_paths['actions']);env.current=env.stage_file('unigrams/candidate.db')
    from .corrections import apply
    return {'unigram_additions':result['unigram_additions'],'bigram_additions':result['bigram_additions'],'counts_after':result['counts_after'],'post_generation_corrections':apply(env,'post-generation')}

@stage('pruning',('generation',))
def pruning_stage(env,options):
    from .bigram_readings import restrict
    reading_gate=restrict(env)
    from .pruning_rules import Model,select_rows,audit_whole_context
    import csv,gc
    results=[{'context_reading_gate':reading_gate}];policy=env.rules['pruning']
    for name in policy['stages']:
        env.log.emit('RULE '+name+' BEGIN');model=Model(env.current,policy);rows=select_rows(model,name)
        changed=model.ordinary_changes(rows)
        if name!='whole' and changed:raise ValueError('Pruning changed ordinary-node winners: '+name)
        target=env.stage_file(name+'.db');env.copy_current(target)
        with connect(target,env.log,write=True) as db:
            for row in rows:
                actual=db.execute('SELECT qstring,previous,current,probability FROM bigrams WHERE rowid=?',(row['rowid'],)).fetchone()
                if actual!=(row['qstring'],row['previous'],row['current'],row['probability']):raise ValueError('Selected Bigram changed')
                db.execute('DELETE FROM bigrams WHERE rowid=?',(row['rowid'],))
        plan=env.stage_file(name+'-selected.tsv')
        with plan.open('w') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]) if rows else ['rowid','reason'],delimiter='\t');writer.writeheader();writer.writerows(rows)
        before=fingerprint(env.current,{row['rowid'] for row in rows});after=fingerprint(target)
        if before!=after:raise ValueError('Pruning changed preserved data')
        result={'stage':name,'removed':len(rows),'remaining':after['tables']['bigrams']['rows'],'ordinary_state_changes':changed};results.append(result);env.log.emit(json.dumps(result));env.current=target
        del model,rows;gc.collect()
    model=Model(env.current,policy);audit=audit_whole_context(model);env.write_json('whole-word-audit.json',audit)
    results.append({'audit_rows':len(audit),'stricter_screen_passed':sum(r['passes_stricter_screen'] for r in audit),'audit_only':True})
    from .corrections import apply
    results.append({'post_pruning_corrections':apply(env,'post-pruning')})
    return {'stages':results}

@stage('company_unigrams',('pruning',))
def company_unigram_stage(env,options):
    from .corpus_statistics import add_company_unigrams
    return add_company_unigrams(env)

@stage('integrity',('pruning',))
def integrity_stage(env,options):
    if env.action in ('all','build'):
        from .corrections import verify_applied
        verify_applied(env)
    seed=fingerprint(env.seed);current=fingerprint(env.current)
    if seed['schema']!=current['schema'] or any(v!=current['tables'][k] for k,v in seed['tables'].items() if k not in ('unigrams','bigrams')):raise ValueError('Non-model tables changed')
    return validate(env.current,env.log)

@stage('validation',('integrity',))
def validation_stage(env,options):
    from .validation import run
    return run(env)

@stage('report',('validation',))
def report_stage(env,options):
    target=env.current
    if env.action!='validate':
        target=env.output/'candidate.db';before=fingerprint(env.current);env.copy_current(target)
        env.log.emit('COMPACT '+str(target))
        with connect(target,env.log,write=True) as db:db.execute('VACUUM')
        if fingerprint(target)!=before:raise ValueError('Compaction changed logical rows or rowids')
    metrics=validate(target,env.log);v=env.validation_result;decision='not-evaluated' if v is None else 'within-threshold' if v['within_threshold'] else 'rejected'
    summary={'action':env.action,'status':'isolated candidate; '+decision,'adopted':False,'candidate':str(target),**metrics,'stages':env.results}
    if hasattr(env,'source_statistics'):
        stats=env.source_statistics
        summary['corpus_statistics']={'source_id':stats.metadata['source_id'],'articles':stats.metadata['articles'],
            'unigram_rows':len(stats.unigram_rows),'bigram_rows':len(stats.bigram_rows),
            'payload_sha256':stats.metadata['payload_sha256']}
    if hasattr(env,'native_engine_info'):summary['native_engine']=env.native_engine_info
    if v:summary.update(action_delta=v['comparisons']['candidate']['delta'],maximum_regression_actions=v['maximum_regression_actions'])
    if hasattr(env,'unigram_total_count'):
        from .logging import digest
        summary['unigram_total_count']=env.unigram_total_count
        summary['source_build']={'cin_reading_frequencies':{'file':'sources/cin-character-reading-frequencies.tsv','sha256':digest(env.generated_reading_frequencies)},'unigram_metadata':'sources/unigram-metadata.json'}
    env.write_json('summary.json',summary)
    lines=['# chichi77 模型重建結果','',f'狀態：{summary["status"]}；正式 DB 未修改。',f'候選：{target}',f'Unigram：{metrics["unigrams"]:,}；Bigram：{metrics["bigrams"]:,}',f'SHA-256：`{metrics["sha256"]}`','']
    if v:
        c=v['comparisons']['candidate'];lines += [f'{len(v["identity"]["articles"])} 篇計分：正式 {c["before"]:,}，候選 {c["after"]:,}，差異 {c["delta"]:+,}。',f'改善 {c["improved_articles"]}、相同 {c["unchanged_articles"]}、退步 {c["regressed_articles"]}；修正動作差 {c["correction_action_delta"]:+,}。','',f'完整逐篇、逐字及未排除動作：`{env.output}/benchmark/comparison.json`。']
    (env.output/'REVIEW.md').write_text('\n'.join(lines)+'\n');return {k:v for k,v in summary.items() if k!='stages'}
