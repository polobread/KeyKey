"""Behavioral checks for portable corpus training and omission/company boundaries."""
import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(HERE))
from keykey_model.corpus_statistics import (cut_events, train_records, write_tables, load_tables,
                                            Statistics, configured, add_company_unigrams, SOURCE_POLICY_VERSION, source_policy_identity)
from keykey_model.readings import query_for_reading
from keykey_model.numbers import NumberRules
from keykey_model.bigram import build
from keykey_model.source_training import validation_identity

Q=query_for_reading('ㄅㄚ')
class Lex:
    def __init__(self,characters):self.words={c:[(Q,-1)] for c in characters}
    def segment(self,text):return [{'query':Q*len(text)}]
class Quiet:
    def path(self,*args):pass
    def emit(self,*args):pass
    def progress(self,*args):pass

class CorpusStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.numbers=NumberRules(json.loads((HERE/'rules/numbers.json').read_text()))
    def train(self,source,cut,companies=(),characters=None):
        records=[{'id':'one','text':source,'cut':cut}]
        spans=[{'text':w,'start':start,'end':start+len(w)} for w,start in companies]
        return train_records(records,{'one':{'unigram_only':spans}},Lex(characters or source),7,self.numbers,lambda w:False)
    def meta(self):
        identity,_=validation_identity({})
        return {'source_policy_version':SOURCE_POLICY_VERSION,'source_policy_sha256':source_policy_identity(),'source_id':'fixture','articles':1,'validation_identity':identity}
    def test_names_and_puns_omit_content_without_bridge_or_false_sentence_edges(self):
        s=self.train('甲王小明乙。丙情億相挺甲。','甲 〖王小明〗 乙。丙 〖情億相挺〗 甲。')
        self.assertEqual({w for q,w in s.unigrams},{'甲','乙','丙'})
        pairs={(a,b) for qa,a,qb,b in s.pairs}
        self.assertEqual(pairs,{('','甲'),('乙',''),('','丙'),('甲','')})
        self.assertEqual(s.excluded_spans,2)
    def test_reference_cin_fallback_cannot_introduce_absent_rebuilt_character(self):
        from keykey_model.source_training import freeze_reading_lexicon
        lex=SimpleNamespace(words={'甲':[(Q,-1)],'个':[(Q,-1)],'甲个':[(Q*2,-1)]},character_fallback_readings={'个':Q})
        freeze_reading_lexicon(lex,{'甲':{Q}})
        lex.segment=lambda text:[{'query':Q*len(text)}]
        stats=train_records([{'id':'one','text':'甲个甲。','cut':'甲 个 甲。'}],{'one':{'unigram_only':[]}},lex,7,self.numbers,lambda w:False)
        self.assertNotIn('个',lex.words)
        self.assertEqual(stats.deferred['个','unencodable-character',False],1)
        self.assertNotIn((Q,'甲',Q,'甲'),stats.pairs)
    def test_company_is_one_unigram_with_no_edges_or_bridge(self):
        source='甲微笑單車公司乙。';s=self.train(source,'甲 微笑單車公司 乙。',[('微笑單車公司',1)])
        self.assertEqual(sum(n for (q,w),n in s.companies.items() if w=='微笑單車公司'),1)
        self.assertEqual({(a,b) for qa,a,qb,b in s.pairs},{('','甲'),('乙','')})
    def test_company_occurrence_does_not_suppress_ordinary_same_word(self):
        source='與統一合作。將統一標準。';s=self.train(source,'與 統一 合作。將 統一 標準。',[('統一',1)])
        pairs={(a,b) for qa,a,qb,b in s.pairs}
        self.assertIn(('將','統一'),pairs);self.assertIn(('統一','標準'),pairs)
        self.assertNotIn(('與','統一'),pairs);self.assertNotIn(('與','合作'),pairs)
        rows=[r for r in s.unigram_rows() if r['word']=='統一'];self.assertEqual(rows[0]['count'],2)
        self.assertEqual(rows[0]['ordinary_count'],1);self.assertEqual(rows[0]['unigram_only_count'],1)
        self.assertEqual(rows[0]['word_documents'],1)
    def test_unencodable_and_long_companies_are_deferred_whole(self):
        source='甲HYPE  Sports乙。丙很長很長股份有限公司甲。'
        s=self.train(source,'甲 HYPE  Sports 乙。丙 很長很長股份有限公司 甲。',[('HYPE  Sports',1),('很長很長股份有限公司',source.index('很長'))])
        self.assertEqual(sum(n for (w,r,co),n in s.deferred.items() if co),2)
        self.assertFalse(s.companies);self.assertEqual({w for q,w in s.unigrams},{'甲','乙','丙'})
    def test_unknown_normal_token_is_a_barrier(self):
        s=self.train('甲罕乙。','甲 罕 乙。',characters='甲乙')
        self.assertEqual({(a,b) for qa,a,qb,b in s.pairs},{('','甲'),('乙','')})
    def test_fidelity_and_partial_company_boundary_rejected(self):
        with self.assertRaises(ValueError):cut_events('甲乙','甲 而 乙',[])
        with self.assertRaises(ValueError):cut_events('甲公司乙','甲 公司乙',[{'text':'公司','start':1,'end':3}])
        with self.assertRaises(ValueError):cut_events('甲乙','甲 〖乙',[])
    def test_mixed_tokens_are_omitted_whole_without_false_edges(self):
        for token in ('甲ㄟ','甲R2乙','甲ＡＣＭＥ乙','ACME_甲','甲-ABC'):
            source='丙'+token+'丁。'
            stats=self.train(source,'丙 '+token+' 丁。')
            self.assertEqual({w for q,w in stats.unigrams},{'丙','丁'})
            self.assertEqual({(a,b) for qa,a,qb,b in stats.pairs},{('','丙'),('丁','')})
            self.assertEqual(stats.deferred[token,'non-Han-or-masked',False],1)

    def test_nonlexical_layout_keeps_chinese_tokens_without_mixed_fragments(self):
        samples=[
            ('甲\xad乙。','甲\xad乙。',{'甲乙'}),
            ('甲─乙。','甲─乙。',{'甲','乙'}),
            ('甲乙。','甲 乙。',{'甲','乙'}),
            ('7.甲乙。','7.甲乙。',{'甲乙'}),
        ]
        for source,cut,expected in samples:
            stats=self.train(source,cut)
            self.assertEqual({w for q,w in stats.unigrams},expected)
        for token in ('3P-甲乙','www.example.tw/甲乙','甲R2乙'):
            stats=self.train('丙'+token+'丁。','丙 '+token+' 丁。')
            self.assertEqual({w for q,w in stats.unigrams},{'丙','丁'})
            self.assertEqual({(a,b) for qa,a,qb,b in stats.pairs},{('','丙'),('丁','')})

    def test_changed_source_implementation_requires_retraining(self):
        stats=self.train('甲乙。','甲 乙。');meta=self.meta()
        meta['source_policy_sha256']['corpus.py']='0'*64
        directory=self.root/'changed-code';write_tables(directory,stats,meta)
        env=SimpleNamespace(config={'corpus_statistics':{'unigram':str(directory/'unigram.tsv'),'bigram':str(directory/'bigram.tsv')}},path=Path,rules={'unigram':{'maximum_phrase_characters':7}})
        with self.assertRaisesRegex(ValueError,'source implementation'):configured(env)

    def test_unknown_reading_is_an_omission_not_a_sentence_boundary(self):
        resolver=SimpleNamespace(resolve=lambda word,q:(None,'unresolved',()) if word=='乙' else (q,'checked',()))
        records=[{'id':'one','text':'甲乙丙。','cut':'甲 乙 丙。'}]
        stats=train_records(records,{'one':{'unigram_only':[]}},Lex('甲乙丙'),7,self.numbers,lambda w:False,resolver)
        self.assertEqual({(a,b) for qa,a,qb,b in stats.pairs},{('','甲'),('丙','')})
        self.assertEqual(stats.deferred['乙','unresolved-sense-checked-reading',False],1)

    def test_old_counted_policy_must_be_retrained(self):
        stats=self.train('甲乙。','甲 乙。');meta=self.meta();meta.pop('source_policy_version')
        directory=self.root/'old';write_tables(directory,stats,meta)
        env=SimpleNamespace(config={'corpus_statistics':{'unigram':str(directory/'unigram.tsv'),'bigram':str(directory/'bigram.tsv')}},path=Path,rules={'unigram':{'maximum_phrase_characters':7}})
        with self.assertRaisesRegex(ValueError,'token/reading policy'):configured(env)

    def test_round_trip_and_mixed_or_tampered_bundle_rejected(self):
        s=self.train('甲乙。','甲 乙。');directory=self.root/'a';write_tables(directory,s,self.meta())
        loaded=load_tables(directory/'unigram.tsv',directory/'bigram.tsv')
        self.assertEqual(loaded.ordinary_counts,{'甲':1,'乙':1});self.assertEqual(loaded.text_pairs['甲','乙'],1)
        other=self.root/'b';write_tables(other,s,{**self.meta(),'source_id':'another'})
        with self.assertRaises(ValueError):load_tables(directory/'unigram.tsv',other/'bigram.tsv')
        p=directory/'unigram.tsv';p.write_bytes(p.read_bytes()+b'corrupt\n')
        with self.assertRaises(ValueError):load_tables(p,directory/'bigram.tsv')
    def test_company_only_edge_is_rejected_even_with_valid_payload_hash(self):
        s=self.train('甲公司乙。','甲 公司 乙。',[('公司',1)])
        k=Q,'甲',Q*2,'公司';s.pairs[k]=1;s.pair_docs[k].add('one');s.text_pair_docs['甲','公司'].add('one')
        d=self.root/'bundle';write_tables(d,s,self.meta())
        with self.assertRaisesRegex(ValueError,'Company-only'):load_tables(d/'unigram.tsv',d/'bigram.tsv')
    def test_changed_holdout_identity_requires_retraining(self):
        d=self.root/'bundle';s=self.train('甲乙。','甲 乙。');write_tables(d,s,self.meta())
        hold=self.root/'hold.md';hold.write_text('甲 乙。')
        env=SimpleNamespace(config={'corpus_statistics':{'unigram':str(d/'unigram.tsv'),'bigram':str(d/'bigram.tsv')},'validation':{'glob':str(hold),'expected_count':1}},path=Path,resolve_string=lambda x:x,rules={'unigram':{'maximum_phrase_characters':7}})
        with self.assertRaisesRegex(ValueError,'holdout identity'):configured(env)
    def test_changed_suppression_rules_and_duplicate_source_ids_are_rejected(self):
        from hashlib import sha256
        rules={key:HERE/'rules'/(key+'.json') for key in ('numbers','geography','unigram')}
        rules['training_readings']=HERE/'rules/training-readings.json'
        metadata={**self.meta(),'rule_sha256':{key:sha256(p.read_bytes()).hexdigest() for key,p in rules.items()}}
        s=self.train('甲乙。','甲 乙。');d=self.root/'bundle';write_tables(d,s,metadata)
        env=SimpleNamespace(config={'corpus_statistics':{'unigram':str(d/'unigram.tsv'),'bigram':str(d/'bigram.tsv')}},path=Path,resolve_string=lambda x:x,rules={'unigram':{'maximum_phrase_characters':7}},rule_paths=rules)
        replacement=self.root/'numbers.json';replacement.write_text('{}');env.rule_paths={**rules,'numbers':replacement}
        with self.assertRaisesRegex(ValueError,'rules changed'):configured(env)
        env.rule_paths=rules;env.config['training_sources']=[{'id':'fixture'}]
        with self.assertRaisesRegex(ValueError,'duplicates a training'):configured(env)
    def test_source_only_bigram_retains_observed_reading(self):
        base=self.root/'base.db';db=sqlite3.connect(base)
        db.executescript('CREATE TABLE unigrams(qstring TEXT,current TEXT,probability REAL,backoff REAL);CREATE TABLE bigrams(qstring TEXT,previous TEXT,current TEXT,probability REAL);')
        alternate=query_for_reading('ㄅㄛ')
        db.executemany('INSERT INTO unigrams VALUES(?,?,?,0)',[(Q,'甲',-1),(alternate,'甲',-2),(Q,'乙',-1),('!','',0),('$','',0),('*','',-99)]);db.commit();db.close()
        s=self.train('甲乙。','甲 乙。');d=self.root/'bundle';write_tables(d,s,self.meta());stats=load_tables(d/'unigram.tsv',d/'bigram.tsv')
        env=SimpleNamespace(config={'bigram':{'prior':1000.0,'count_cap':1}},rules={'numbers':json.loads((HERE/'rules/numbers.json').read_text()),'geography':{'names':[],'full_pattern':'(?!)','suffix_pattern':'(?!)','minimum_suffix_length':4}},current=base,log=Quiet(),pairs=stats.text_pairs,ai_pairs={},source_statistics=stats)
        env.stage_file=lambda n:self.root/n;env.copy_current=lambda p:shutil.copyfile(env.current,p)
        build(env)
        with closing(sqlite3.connect(env.current)) as db:
            rows=db.execute('SELECT qstring FROM bigrams WHERE previous="甲" AND current="乙"').fetchall()
        self.assertEqual(rows,[(Q+' '+Q,)])
    def test_legacy_reading_expansion_keeps_right_then_left_row_order(self):
        base=self.root/'legacy.db';db=sqlite3.connect(base)
        db.executescript('CREATE TABLE unigrams(qstring TEXT,current TEXT,probability REAL,backoff REAL);CREATE TABLE bigrams(qstring TEXT,previous TEXT,current TEXT,probability REAL);')
        alternate=query_for_reading('ㄅㄛ')
        db.executemany('INSERT INTO unigrams VALUES(?,?,?,0)',[(Q,'甲',-1),(alternate,'甲',-2),(Q,'乙',-1),(alternate,'乙',-2),('!','',0),('$','',0),('*','',-99)]);db.commit();db.close()
        env=SimpleNamespace(config={'bigram':{'prior':1000.0,'count_cap':1}},rules={'numbers':json.loads((HERE/'rules/numbers.json').read_text()),'geography':{'names':[],'full_pattern':'(?!)','suffix_pattern':'(?!)','minimum_suffix_length':4}},current=base,log=Quiet(),pairs={('','甲'):1,('甲','乙'):1,('乙',''):1})
        env.stage_file=lambda n:self.root/n;env.copy_current=lambda p:shutil.copyfile(env.current,p)
        build(env)
        with closing(sqlite3.connect(env.current)) as db:
            rows=[r[0] for r in db.execute('SELECT qstring FROM bigrams WHERE previous="甲" AND current="乙" ORDER BY rowid')]
        order=sorted([Q,alternate]);self.assertEqual(rows,[a+' '+b for b in order for a in order])
    def test_company_stage_adds_only_unigram_and_preserves_existing_values(self):
        base=self.root/'base.db';db=sqlite3.connect(base)
        db.executescript('CREATE TABLE unigrams(qstring TEXT,current TEXT,probability REAL,backoff REAL);CREATE TABLE bigrams(qstring TEXT,previous TEXT,current TEXT,probability REAL);')
        db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(Q,'甲',-1));db.execute('INSERT INTO bigrams VALUES(?,?,?,?)',(Q+' '+Q,'甲','甲',-1));db.commit();db.close()
        s=self.train('甲公司乙。','甲 公司 乙。',[('公司',1)]);d=self.root/'bundle';write_tables(d,s,self.meta());stats=load_tables(d/'unigram.tsv',d/'bigram.tsv')
        env=SimpleNamespace(config={'corpus_statistics':{'unigram':'unused','bigram':'unused'}},source_statistics=stats,rules={'unigram':json.loads((HERE/'rules/unigram.json').read_text())},unigram_total_count=1000,current=base,log=Quiet())
        env.stage_file=lambda n:self.root/n;env.copy_current=lambda p:shutil.copyfile(env.current,p);env.write_json=lambda *x:None
        result=add_company_unigrams(env);self.assertEqual(result['added'],1)
        with closing(sqlite3.connect(env.current)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM bigrams').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT probability FROM unigrams WHERE current="甲"').fetchone()[0],-1)
            self.assertEqual(db.execute('SELECT current FROM unigrams WHERE current="公司"').fetchone()[0],'公司')

if __name__=='__main__':unittest.main()
