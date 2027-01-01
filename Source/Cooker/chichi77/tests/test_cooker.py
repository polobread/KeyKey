"""Behavioral tests for model boundaries, rule corrections and isolation."""
import csv,gzip,json,math,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from contextlib import contextmanager
@contextmanager
def fixture_db(path):
    db=sqlite3.connect(path)
    try:
        with db:yield db
    finally:db.close()
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from keykey_model.corpus import parse_cut,edges,collect,load_training
from keykey_model.numbers import NumberRules
from keykey_model.corrections import apply
from keykey_model.database import fingerprint
from keykey_model.bigram import build
from keykey_model.pruning_rules import Model,select_rows
from keykey_model.readings import query_for_reading,reading

class QuietLog:
    def path(self,*args):pass
    def emit(self,*args):pass
    def progress(self,*args):pass

class DatabaseFixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.output=self.root/'out';self.output.mkdir();(self.output/'corpus').mkdir()
        self.base=self.root/'source.db'
        with fixture_db(self.base) as db:
            db.executescript('CREATE TABLE unigrams(qstring TEXT,current TEXT,probability REAL,backoff REAL);CREATE TABLE bigrams(qstring TEXT,previous TEXT,current TEXT,probability REAL);CREATE TABLE other(value TEXT);INSERT INTO other VALUES("keep");')
            db.executemany('INSERT INTO unigrams VALUES(?,?,?,?)',[('!','',0,0),('$','',0,0),('*','',-99,0),('aa','甲',-1,0),('bb','乙',-1,0),('cc','丙',-2,0)])
        self.env=SimpleNamespace(output=self.output,current=self.base,log=QuietLog(),rule_paths={},rules={},config={},training_articles=[])
        self.env.stage_file=lambda n:self.output/n
        self.env.copy_current=lambda p:__import__('shutil').copyfile(self.env.current,p)
        self.env.write_json=lambda n,v:(self.output/n).write_text(json.dumps(v,ensure_ascii=False))
        self.env.path=lambda p:Path(p)
        self.env.resolve_string=lambda p:p
    def corrections(self,rows):
        path=self.root/'fix.tsv';fields=['id','action','phase','qstring','previous','current','probability','expected_probability','reason']
        with path.open('w') as f:
            w=csv.DictWriter(f,fieldnames=fields,delimiter='\t');w.writeheader();w.writerows(rows)
        self.env.rule_paths['corrections']=path
    def row(self,**kwargs):
        return dict(id='review-1',action='set-unigram',phase='post-training',qstring='aa',previous='',current='甲',probability='-2',expected_probability='-1',reason='reviewed test',**kwargs)
class Fixture(DatabaseFixture):
    def test_correction_requires_exact_old_value_and_preserves_source(self):
        before=fingerprint(self.base);row=self.row();row['expected_probability']='-3';self.corrections([row])
        with self.assertRaisesRegex(ValueError,'Stale'):apply(self.env,'post-training')
        self.assertEqual(fingerprint(self.base),before)
    def test_conflicting_corrections_rollback(self):
        before=fingerprint(self.base);self.corrections([self.row(),self.row()])
        with self.assertRaisesRegex(ValueError,'Duplicate correction ID|Conflicting'):apply(self.env,'post-training')
        self.assertEqual(fingerprint(self.base),before)
    def test_phase_specific_correction_and_retained_nonmodel_tables(self):
        before=fingerprint(self.base);self.corrections([self.row()]);self.assertEqual(apply(self.env,'pre-training')['applied'],0)
        self.assertEqual(apply(self.env,'post-training')['applied'],1)
        with fixture_db(self.env.current) as db:self.assertEqual(db.execute('SELECT probability FROM unigrams WHERE current="甲"').fetchone()[0],-2)
        self.assertEqual(fingerprint(self.base),before)
        self.assertEqual(fingerprint(self.env.current)['tables']['other'],before['tables']['other'])
    def test_name_boundary_has_no_false_bos_eos_or_bridge(self):
        runs,names=parse_cut('甲 乙〖姓名〗丙 甲。');pairs=list(edges(runs))
        self.assertEqual(pairs,[('','甲'),('甲','乙'),('丙','甲'),('甲','')]);self.assertEqual(names,[(2,4,'姓名')])
    def test_malformed_marker_rejected(self):
        with self.assertRaises(ValueError):parse_cut('甲〖姓名 乙。')
    def test_line_dedup_and_new_article_contribute_new_pairs(self):
        self.env.training_articles=[{'id':'one','cut':'# 標題\n甲 乙。\n甲 乙。'},{'id':'two','cut':'甲 乙。\n丙 甲。'}]
        result=collect(self.env)
        self.assertEqual(result['unique_lines'],2);self.assertEqual(self.env.pairs['甲','乙'],1);self.assertEqual(self.env.pairs['丙','甲'],1)
    def test_validation_filename_is_rejected_as_training(self):
        p=self.root/'tw-corpus-0001.md';p.write_text('甲 乙。')
        self.env.config={'training_sources':[{'id':'bad','role':'training','glob':str(p)}]}
        with self.assertRaisesRegex(ValueError,'Validation article'):load_training(self.env)
    def test_no_fixed_training_population_and_duplicate_roster_rejected(self):
        for name in ['new-1','new-2','new-3']:(self.root/(name+'.md')).write_text('甲 乙。')
        spec={'id':'extra','role':'training','glob':str(self.root/'new-*.md')};self.env.config={'training_sources':[spec]}
        self.assertEqual(load_training(self.env)['articles'],3)
        self.env.config['training_sources'].append({**spec,'id':'duplicate'})
        with self.assertRaisesRegex(ValueError,'Duplicate training'):load_training(self.env)
    def test_python_smoothing_and_backoff_are_not_raw_counts(self):
        self.env.rules={'numbers':json.loads((HERE/'rules/numbers.json').read_text()),'geography':{'names':[],'full_pattern':'(?!)','suffix_pattern':'(?!)','minimum_suffix_length':4}}
        self.env.config={'bigram':{'prior':1000.0,'count_cap':1}};self.env.pairs={('','甲'):7,('甲','乙'):9,('乙',''):7}
        result=build(self.env)
        self.assertEqual(result['bigrams'],3)
        with fixture_db(self.env.current) as db:
            score=db.execute('SELECT probability FROM bigrams WHERE previous="甲"').fetchone()[0]
            self.assertEqual(score,math.log10((1+1000*.1)/1001))
            self.assertEqual(db.execute('SELECT backoff FROM unigrams WHERE current="甲"').fetchone()[0],math.log10(1000/1001))
        with fixture_db(self.base) as db:self.assertEqual(db.execute('SELECT count(*) FROM bigrams').fetchone()[0],0)
    def test_eos_prune_preserves_tie_policy(self):
        with fixture_db(self.base) as db:db.execute('INSERT INTO bigrams VALUES("aa $","甲","",-1)')
        p=json.loads((HERE/'rules/pruning.json').read_text());m=Model(self.base,p)
        self.assertEqual(len(select_rows(m,'eos')),1)
        self.assertEqual(m.ordinary_changes(select_rows(m,'eos')),0)
    def test_number_unit_rule_scales_without_enumerated_values(self):
        rule=NumberRules(json.loads((HERE/'rules/numbers.json').read_text()))
        for text in ['三十二','一九九九','兩萬零二','32','３２','００３','1,234.50','那三','第32','每３２']:
            self.assertTrue(rule.joins(text,'杯'),text)
        for text in ['第','這','中午','1.2.3','A123','三百百']:
            self.assertFalse(rule.joins(text,'杯'),text)
        self.assertFalse(rule.joins('三','一杯'));self.assertFalse(rule.joins('三','茶'))
    def test_reading_roundtrip_and_invalid_component(self):
        for value in ['ㄓㄨㄥ','ㄒㄧㄥˊ','ㄓㄨˊ','ㄌㄜ˙']:self.assertEqual(reading(query_for_reading(value)),value)
        with self.assertRaises(ValueError):query_for_reading('ㄓㄔㄨ')

class LexicalSourceTest(DatabaseFixture):
    def setup_sources(self,filename='phrase.general.tsv',phase='auto'):
        from raw_fixture import setup_sources
        return setup_sources(self,filename,phase)
    def test_registered_lexicon_source_adds_word_but_preserves_seed(self):
        prepare,source=self.setup_sources();before=fingerprint(self.base)
        result=prepare(self.env);self.assertEqual(result['ordinary_sources'],2)
        with fixture_db(self.env.current) as db:
            self.assertEqual(db.execute('SELECT probability FROM unigrams WHERE current="丙丁"').fetchone()[0],math.log10(1/self.env.unigram_total_count))
        self.assertEqual(fingerprint(self.base),before)
    def test_reviewed_correction_owns_its_new_word(self):
        prepare,source=self.setup_sources()
        row=self.row();row.update(action='add-unigram',qstring='ccdd',current='丙丁',expected_probability='')
        self.corrections([row]);result=prepare(self.env)
        self.assertEqual(result['ordinary_sources'],1)
        audit=json.loads((self.output/'lexicon-sources.json').read_text());self.assertTrue(any(r['status']=='reserved-reviewed-correction' for r in audit))
    def test_names_are_deferred_and_cannot_enter_bigram_training(self):
        from keykey_model.lexicon import after_training
        prepare,source=self.setup_sources('phrase.people-test.tsv');result=prepare(self.env)
        self.assertEqual(result['ordinary_sources'],1);self.assertEqual(result['post_training_words'],1)
        with fixture_db(self.env.current) as db:self.assertFalse(db.execute('SELECT 1 FROM unigrams WHERE current="丙丁"').fetchone())
        after_training(self.env)
        with fixture_db(self.env.current) as db:
            self.assertTrue(db.execute('SELECT 1 FROM unigrams WHERE current="丙丁"').fetchone())
            self.assertEqual(db.execute('SELECT count(*) FROM bigrams').fetchone()[0],0)
    def test_post_training_word_is_below_existing_non_mcp_homophone(self):
        from keykey_model.lexicon import after_training
        prepare,source=self.setup_sources('phrase.people-test.tsv');prepare(self.env)
        q=''.join(query_for_reading(x) for x in ['ㄅㄧㄥˇ','ㄉㄧㄥ'])
        with fixture_db(self.env.current) as db:db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,'餅釘',-4))
        after_training(self.env)
        with fixture_db(self.env.current) as db:self.assertLessEqual(db.execute('SELECT probability FROM unigrams WHERE current="丙丁"').fetchone()[0],-6)
    def test_forcing_names_into_training_is_rejected(self):
        prepare,source=self.setup_sources('phrase.people-test.tsv','pre-training')
        with self.assertRaisesRegex(ValueError,'cannot participate'):prepare(self.env)


    def test_post_training_reservation_uses_full_reading_key_not_entire_word(self):
        from keykey_model.lexicon import after_training
        prepare,source=self.setup_sources()
        phrase=Path(self.env.config['raw_lexicon']['phrase_supplement'])
        with phrase.open('a') as f:
            f.write('丙丁\t1\tㄅㄧㄥˋ ㄉㄧㄥ\t0\t0\treviewed alternative\tpost-training\tadd\n')
        prepare(self.env)
        regular=''.join(query_for_reading(s) for s in ['ㄅㄧㄥˇ','ㄉㄧㄥ'])
        alternate=''.join(query_for_reading(s) for s in ['ㄅㄧㄥˋ','ㄉㄧㄥ'])
        with fixture_db(self.env.current) as db:
            self.assertTrue(db.execute('SELECT 1 FROM unigrams WHERE qstring=? AND current=?',(regular,'丙丁')).fetchone())
            self.assertFalse(db.execute('SELECT 1 FROM unigrams WHERE qstring=? AND current=?',(alternate,'丙丁')).fetchone())
        self.assertNotIn('丙丁',self.env.blocked_training_words)
        after_training(self.env)
        with fixture_db(self.env.current) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM unigrams WHERE current=?',('丙丁',)).fetchone()[0],2)


    def test_all_training_inference_routes_respect_post_training_reading_keys(self):
        from keykey_model.training_vocabulary import build
        from keykey_model.lexicon import after_training
        prepare,source=self.setup_sources()
        phrase=Path(self.env.config['raw_lexicon']['phrase_supplement'])
        with phrase.open('a') as f:
            f.write('甲甲\t1\tㄐㄧㄚˇ ㄐㄧㄚˇ\t0\t0\tpost-training fixture\tpost-training\tadd\n')
        prepare(self.env)
        self.env.training_articles=[{'id':'one','cut':'甲甲。'},{'id':'two','cut':'甲甲 乙。'}]
        self.env.rules['unigram']['variants']=[];self.env.rules['unigram']['derived_words']=[]
        data=json.loads((HERE/'rules/training-readings.json').read_text())
        data['single_reading_support']=[];data['word_readings']=[]
        self.env.rules['training_readings']=data
        self.env.rules['pruning']=json.loads((HERE/'rules/pruning.json').read_text())
        self.env.rules['geography']=json.loads((HERE/'rules/geography.json').read_text())
        self.env.rules['numbers']=json.loads((HERE/'rules/numbers.json').read_text())
        build(self.env)
        with fixture_db(self.env.current) as db:
            self.assertFalse(db.execute('SELECT 1 FROM unigrams WHERE current=?',('甲甲',)).fetchone())
        after_training(self.env)
        with fixture_db(self.env.current) as db:
            self.assertTrue(db.execute('SELECT 1 FROM unigrams WHERE current=?',('甲甲',)).fetchone())


class PipelineExtensionTest(unittest.TestCase):
    def test_config_inheritance_is_deep_and_rejects_cycles(self):
        from build import load_config
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();(root/'parent.json').write_text(json.dumps({'rules':{'actions':'a','numbers':'n'},'stages':[1]}))
            (root/'child.json').write_text(json.dumps({'extends':'parent.json','rules':{'actions':'new'},'stages':[2]}))
            cfg=load_config(root/'child.json');self.assertEqual(cfg['rules'],{'actions':str(root/'new'),'numbers':str(root/'n')});self.assertEqual(cfg['stages'],[2])
            (root/'parent.json').write_text(json.dumps({'extends':'child.json'}))
            with self.assertRaisesRegex(ValueError,'Cyclic'):load_config(root/'child.json')
    def test_declared_plugin_runs_and_unknown_dependency_fails_before_models(self):
        import shutil
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cooker=root/'Source/Cooker/chichi77';shutil.copytree(HERE,cooker)
            data=root/'data';data.mkdir();(data/'manifest.json').write_text('{"unigram_total_count":1000}')
            (data/'aliases.json').write_text('{}')
            plugin=cooker/'keykey_model/plugins/sample.py'
            plugin.write_text("from keykey_model.pipeline import stage\n@stage('sample')\ndef run(env,options):\n    env.write_json('plugin-result.json',options)\n    env.log.progress('plugin evidence',3,3)\n    return {'processed':3}\n")
            config={'schema':1,'seed_database':str(data/'unused.db'),'reference_database':str(data/'unused.db'),'rules':{'aliases':str(data/'aliases.json')},'source_word_globs':[],'unigram_manifest':str(data/'manifest.json'),'plugins':['keykey_model.plugins.sample'],'stages':[{'id':'extra','type':'sample','options':{'enabled':True}}]}
            path=data/'config.json';path.write_text(json.dumps(config));output=root/'Installer/local-builds/plugin'
            command=[sys.executable,'-B',str(cooker/'build.py'),'all','--config',str(path),'--engine',sys.executable,'--output',str(output)]
            result=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads((output/'plugin-result.json').read_text()),{'enabled':True})
            self.assertIn('3/3',result.stdout);self.assertIn(str(plugin.resolve()),result.stdout)
            config['stages']=[{'id':'bad','type':'bigram'}];path.write_text(json.dumps(config));bad=root/'Installer/local-builds/bad'
            command[-1]=str(bad);result=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(result.returncode,1);self.assertIn('dependencies',result.stderr)
            self.assertEqual(json.loads((bad/'run.json').read_text())['status'],'failed');self.assertFalse((bad/'candidate.db').exists())


class AuditTest(unittest.TestCase):
    def test_input_write_and_sqlite_rw_are_blocked_and_failure_manifest_is_saved(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);out=root/'out';out.mkdir();source=root/'source.txt';source.write_text('original')
            script='''import sys\nfrom pathlib import Path\nfrom keykey_model.logging import RunLog\nimport sqlite3\np=Path(sys.argv[1]);source=Path(sys.argv[2]);log=RunLog(p);log.install()\nassert source.read_text()=='original'\nfor action in (lambda:source.write_text('bad'),lambda:sqlite3.connect(source)):\n try:action()\n except PermissionError:pass\n else:raise AssertionError('write escaped output')\nlog.finish('verified',{})\n'''
            result=subprocess.run([sys.executable,'-B','-c',script,str(out),str(source)],env={**__import__('os').environ,'PYTHONPATH':str(HERE)},capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(source.read_text(),'original')
            run=json.loads((out/'run.json').read_text());self.assertIn(str(source.resolve()),run['protected_inputs']);self.assertIn(str(source.resolve()),result.stdout)


class CorrectionCoverageTest(DatabaseFixture):
    def test_misspelled_phase_is_rejected_even_when_another_phase_is_requested(self):
        row=self.row();row['phase']='post-traning';self.corrections([row])
        with self.assertRaisesRegex(ValueError,'Unknown correction phase'):
            apply(self.env,'pre-training')
        self.assertFalse((self.output/'corrections-pre-training.db').exists())

    def test_unknown_action_is_rejected_before_any_copy(self):
        row=self.row();row['action']='set-ungiram';self.corrections([row])
        with self.assertRaisesRegex(ValueError,'Unknown correction action'):
            apply(self.env,'post-training')
        self.assertEqual(list(self.output.glob('*.db')),[])

    def test_duplicate_ids_across_distinct_keys_are_rejected(self):
        first=self.row();second={**first,'qstring':'bb','current':'乙'}
        self.corrections([first,second])
        with self.assertRaisesRegex(ValueError,'Duplicate correction ID'):
            apply(self.env,'post-training')

    def test_valid_but_unplanned_correction_cannot_be_ignored(self):
        from keykey_model.corrections import load_rules,check_coverage
        self.corrections([self.row()])
        with self.assertRaisesRegex(ValueError,'no planned application stage'):
            check_coverage(load_rules(self.env.rule_paths['corrections']),
                           [({'type':'corpus'},None)])

    def test_application_receipt_requires_every_id_and_forbids_reapplication(self):
        from keykey_model.corrections import verify_applied
        self.corrections([self.row()])
        with self.assertRaisesRegex(ValueError,'Unapplied'):
            verify_applied(self.env)
        apply(self.env,'post-training')
        self.assertEqual(verify_applied(self.env)['applied'],1)
        with self.assertRaisesRegex(ValueError,'more than once'):
            apply(self.env,'post-training')

    def test_nonfinite_score_in_unused_phase_is_rejected(self):
        row=self.row();row['probability']='nan';self.corrections([row])
        with self.assertRaisesRegex(ValueError,'Nonfinite'):
            apply(self.env,'post-pruning')


class RelativeConfigTest(unittest.TestCase):
    def test_nested_profile_preserves_parent_paths_and_anchors_own_overrides(self):
        from build import load_config
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();profiles=root/'profiles';profiles.mkdir()
            (root/'base.json').write_text(json.dumps({
                'seed_database':'inputs/seed.db',
                'rules':{'actions':'rules/actions.json'},'paths':{'extra':'custom/input.tsv'},
                'training_sources':[{'glob':'articles/*.md'}],
                'runtime':{'engine':'tools/engine','output_root':'runs'}
            }))
            child=profiles/'daily.json';child.write_text(json.dumps({
                'extends':'../base.json','rules':{'corrections':'fixes.tsv'}
            }))
            config=load_config(child)
            self.assertEqual(config['seed_database'],str(root/'inputs/seed.db'))
            self.assertEqual(config['paths']['extra'],str(root/'custom/input.tsv'))
            self.assertEqual(config['training_sources'][0]['glob'],str(root/'articles/*.md'))
            self.assertEqual(config['runtime']['output_root'],str(root/'runs'))
            self.assertEqual(config['runtime']['engine'],str(root/'tools/engine'))
            self.assertEqual(config['rules']['corrections'],str(profiles/'fixes.tsv'))

    def test_source_override_preserves_reference_roster_and_holdout(self):
        from keykey_model.configuration import source_override
        config={
            'seed_database':'/old/official.db','reference_database':'/old/official.db',
            'unigram_roster':'/old/cooker/roster.gz',
            'training_sources':[{'glob':'/old/articles/*.md'}],
            'lexicon_sources':[{'glob':'/old/lexicons/*.tsv'}],
            'validation':{'glob':'/old/holdout/*.md','reading_overrides':'/old/readings.tsv'}
        }
        source_override(config,Path('/old'),Path('/frozen'))
        self.assertEqual(config['training_sources'][0]['glob'],'/frozen/articles/*.md')
        self.assertEqual(config['lexicon_sources'][0]['glob'],'/frozen/lexicons/*.tsv')
        self.assertEqual(config['validation']['reading_overrides'],'/frozen/readings.tsv')
        self.assertEqual(config['validation']['glob'],'/old/holdout/*.md')
        self.assertEqual(config['seed_database'],'/old/official.db')
        self.assertEqual(config['unigram_roster'],'/old/cooker/roster.gz')


class ActionEntryTest(unittest.TestCase):
    def fixture(self,root):
        import shutil
        cooker=root/'Source/Cooker/chichi77';shutil.copytree(HERE,cooker)
        data=root/'data';data.mkdir()
        (data/'aliases.json').write_text('{}')
        plugin=cooker/'keykey_model/plugins/probe.py'
        plugin.write_text("from keykey_model.pipeline import stage\n"
            "@stage('probe')\ndef run(env,options):\n"
            "    env.write_json('stage-was-run.json',{'yes':True})\n"
            "    return {'processed':1}\n")
        config={'schema':1,'seed_database':'unused.db','reference_database':'unused.db',
                'rules':{'aliases':'aliases.json'},'plugins':['keykey_model.plugins.probe'],
                'stages':[{'id':'probe','type':'probe'}],
                'runtime':{'source_root':'..','output_root':'../Installer/local-builds/runs'}}
        path=data/'config.json';path.write_text(json.dumps(config))
        return cooker,path,config

    def test_config_only_command_works_from_other_directory_and_check_skips_stages(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cooker,path,config=self.fixture(root)
            elsewhere=root/'elsewhere';elsewhere.mkdir()
            command=[sys.executable,'-B',str(cooker/'build.py'),'check','--config',str(path)]
            result=subprocess.run(command,cwd=elsewhere,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            outputs=list((root/'Installer/local-builds/runs').iterdir());self.assertEqual(len(outputs),1)
            output=outputs[0]
            self.assertFalse((output/'stage-was-run.json').exists())
            self.assertEqual(list(output.rglob('*.db')),[])
            self.assertEqual(json.loads((output/'run.json').read_text())['status'],'completed-check')
            self.assertIn(str((root/'data/aliases.json').resolve()),result.stdout)
            command[3]='all';result=subprocess.run(command,cwd=elsewhere,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            outputs=list((root/'Installer/local-builds/runs').iterdir());self.assertEqual(len(outputs),2)
            self.assertEqual(sum((p/'stage-was-run.json').exists() for p in outputs),1)

    def test_missing_action_and_validate_without_database_fail_before_work(self):
        result=subprocess.run([sys.executable,'-B',str(HERE/'build.py')],capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cooker,path,config=self.fixture(root)
            result=subprocess.run([sys.executable,'-B',str(cooker/'build.py'),'validate',
                '--config',str(path)],capture_output=True,text=True)
            self.assertEqual(result.returncode,1);self.assertIn('requires --database',result.stderr)
            self.assertFalse((root/'Installer').exists())

    def test_check_rejects_missing_training_source_without_building_db(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cooker,path,config=self.fixture(root)
            config['stages']=[{'id':'corpus','type':'corpus'}]
            config['training_sources']=[{'id':'new','role':'training','glob':'missing/*.md'}]
            path.write_text(json.dumps(config))
            result=subprocess.run([sys.executable,'-B',str(cooker/'build.py'),'check',
                '--config',str(path)],capture_output=True,text=True)
            self.assertEqual(result.returncode,1);self.assertIn('Empty training',result.stderr)
            output=next((root/'Installer/local-builds/runs').iterdir())
            self.assertEqual(json.loads((output/'run.json').read_text())['status'],'failed')
            self.assertEqual(list(output.rglob('*.db')),[])

    def test_global_rule_error_is_saved_before_stage_execution(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cooker,path,config=self.fixture(root)
            fix=root/'data/fix.tsv'
            fix.write_text('id\taction\tphase\tqstring\tprevious\tcurrent\tprobability\treason\n'
                           'broken\tset-unigram\tpost-traning\taa\t\t甲\t-2\treview\n')
            config['rules']['corrections']='fix.tsv';path.write_text(json.dumps(config))
            result=subprocess.run([sys.executable,'-B',str(cooker/'build.py'),'all',
                '--config',str(path)],capture_output=True,text=True)
            self.assertEqual(result.returncode,1);self.assertIn('Unknown correction phase',result.stderr)
            output=next((root/'Installer/local-builds/runs').iterdir())
            self.assertFalse((output/'stage-was-run.json').exists())
            run=json.loads((output/'run.json').read_text())
            self.assertEqual(run['status'],'failed');self.assertEqual(run['details']['stage'],'preflight')


if __name__=='__main__':unittest.main()
