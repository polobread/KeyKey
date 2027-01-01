"""Behavioral verification of original-source construction, not a scored roster replay."""
import io,json,math,tempfile,unittest
from contextlib import closing
from pathlib import Path
from collections import defaultdict
from keykey_model.raw_lexicon import SourceLexicon
from keykey_model.cin_sources import load_cin,build_rows
from keykey_model.readings import query_for_reading
from keykey_model.training_vocabulary import minimal_paths
from keykey_model.reading_policy import ReadingPolicy
from keykey_model.configuration import load_config,source_override
HERE=Path(__file__).resolve().parents[1]
POLICY=json.loads((HERE/'rules/unigram.json').read_text())
Q=lambda s:''.join(query_for_reading(x) for x in s.split())
class OriginalUnigramTest(unittest.TestCase):
    def model(self,entries):
        model=SourceLexicon(POLICY)
        for word,count,sound in entries:model.add(word,count,Q(sound),{'file':'raw-fixture','line':1})
        return model
    def test_word_total_is_not_multiplied_by_reading_count(self):
        model=self.model([('行',100,'ㄒㄧㄥˊ'),('行',100,'ㄏㄤˊ'),('銀行',100,'ㄧㄣˊ ㄏㄤˊ')])
        total,rows=model.scores();self.assertEqual(total,200)
        values={q:p for q,w,p,b in rows if w=='行'}
        self.assertAlmostEqual(sum(10**p for p in values.values()),.5)
        self.assertGreater(values[Q('ㄏㄤˊ')],values[Q('ㄒㄧㄥˊ')])
    def test_rebuild_responds_to_count_changes_and_source_deletions(self):
        first=self.model([('甲',10,'ㄐㄧㄚˇ'),('乙',10,'ㄧˇ')])
        changed=self.model([('甲',30,'ㄐㄧㄚˇ'),('乙',10,'ㄧˇ')])
        deleted=self.model([('甲',30,'ㄐㄧㄚˇ')])
        def p(model,word):
            total,rows=model.scores();return total,next(p for q,w,p,b in rows if w==word)
        self.assertEqual(p(first,'甲')[0],20);self.assertEqual(p(changed,'甲')[0],40)
        self.assertAlmostEqual(10**p(changed,'甲')[1],.75)
        self.assertEqual(p(deleted,'甲'),(30,0.0))
        self.assertFalse(any(w=='乙' for q,w,p,b in deleted.scores()[1]))
    def test_cin_count_is_replacement_without_redistributing_other_readings(self):
        model=self.model([('行',100,'ㄒㄧㄥˊ'),('行',100,'ㄏㄤˊ')])
        model.cin_counts['行',Q('ㄏㄤˊ')]=10
        total,rows=model.scores();scores={q:p for q,w,p,b in rows if w=='行'}
        self.assertAlmostEqual(10**scores[Q('ㄏㄤˊ')],.1)
        self.assertAlmostEqual(10**scores[Q('ㄒㄧㄥˊ')],.5)
    def test_supplement_priority_is_max_or_preserve_not_accumulation(self):
        model=self.model([('甲',10,'ㄐㄧㄚˇ')]);origin={'file':'supplement','line':2}
        model.add('甲',3,Q('ㄐㄧㄚˇ'),origin,override=True)
        self.assertEqual(model.scores()[0],10)
        model.add('甲',20,Q('ㄐㄧㄚˇ'),origin,override=True)
        model.add('甲',100,Q('ㄐㄧㄚˇ'),origin,override=False)
        self.assertEqual(model.scores()[0],20)
        self.assertEqual(len(model.queries['甲']),1)
    def test_invalid_mass_or_reading_span_is_rejected(self):
        model=SourceLexicon(POLICY)
        for value in [-1,0,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):model.add('甲',value,Q('ㄐㄧㄚˇ'),{})
        with self.assertRaises(ValueError):model.add('甲乙',1,Q('ㄐㄧㄚˇ'),{})

class OriginalCinTest(unittest.TestCase):
    def test_canonical_alias_is_deduplicated_before_rank_calibration(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'raw.cin'
            path.write_text('%keyname begin\na ㄒ\nb ㄩ\nc ˇ\nd ㄏ\ne ㄨ\n%keyname end\n%chardef begin\ndec 虎\ndec 許\nab 許\nabb 許\n%chardef end\n')
            groups,characters,duplicates=load_cin(path)
            self.assertEqual(len(duplicates),1)
            rows,targets=build_rows(groups,characters,{'虎':10,'許':100},'0.9')
            values={r['qstring']:r for r in rows}
            self.assertEqual(values[Q('ㄏㄨˇ')]['target_count'],'9')
            self.assertEqual(values[Q('ㄒㄩ')]['target_count'],'100')
            self.assertEqual(len(targets),1)
    def test_fractional_calibration_is_positive_and_not_rounded_to_zero(self):
        from keykey_model.cin_sources import Entry
        groups={'aa':[Entry('甲','aa','raw','a',1),Entry('乙','aa','raw','b',2)]}
        rows,_=build_rows(groups,{'甲':{'aa'},'乙':{'aa','bb'}},{'甲':1,'乙':10},'0.1')
        self.assertEqual(rows[0]['target_count'],'0.1')

class TrainingReadingTest(unittest.TestCase):
    def test_known_lexical_component_prevents_character_wide_expansion(self):
        vocab={'合作':{'aabb':-2},'合':{'cc':-1,'dd':-2},'作':{'ee':-1},'案':{'ff':-1}}
        length,paths=minimal_paths('合作案',vocab,8)
        self.assertEqual(length,2);self.assertEqual(paths,{'aabbff':('合作','案')})
    def test_reviewed_senses_filter_new_readings_but_preserve_exact_sources(self):
        data=json.loads((HERE/'rules/training-readings.json').read_text())
        rule=ReadingPolicy(data,lambda w:False)
        good=Q('ㄏㄜˊ ㄗㄨㄛˋ ㄢˋ');bad=Q('ㄍㄜˇ ㄗㄨㄛˊ ㄢˋ')
        self.assertEqual(rule.reasons(good,'合作案',{}),[])
        self.assertTrue(rule.reasons(bad,'合作案',{}))
        self.assertEqual(rule.reasons(bad,'合作案',{'合作案':{bad:'existing full-source reading'}}),[])
    def test_raw_paths_retain_origin_and_follow_only_explicit_source_override(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();child=root/'profiles';child.mkdir()
            (root/'base.json').write_text(json.dumps({'raw_lexicon':{'counts':'input/phrase.occ','cin':'input/raw.cin','supplements':[{'path':'input/supplement.tsv'}]},'reference_database':'fixed.db'}))
            path=child/'profile.json';path.write_text('{"extends":"../base.json"}')
            cfg=load_config(path)
            self.assertEqual(cfg['raw_lexicon']['counts'],str(root/'input/phrase.occ'))
            source_override(cfg,root,root/'new-source')
            self.assertEqual(cfg['raw_lexicon']['supplements'][0]['path'],str(root/'new-source/input/supplement.tsv'))
            self.assertEqual(cfg['reference_database'],str(root/'fixed.db'))

class GeneratedArtifactTest(unittest.TestCase):
    def test_generated_roster_bytes_are_reproducible_across_output_names(self):
        import sqlite3
        from types import SimpleNamespace
        from keykey_model.raw_lexicon import generated_roster
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);source=root/'source.db'
            with closing(sqlite3.connect(source)) as db,db:
                db.execute('CREATE TABLE unigrams(qstring,current,probability,backoff)')
                db.execute('INSERT INTO unigrams VALUES(?,?,?,?)',(Q('ㄐㄧㄚˇ'),'甲',-1,0))
            (root/'sources').mkdir()
            env=SimpleNamespace(output=root,artifacts={},log=SimpleNamespace(path=lambda *a:None))
            a=generated_roster(env,source,'a.tsv.gz');b=generated_roster(env,source,'b.tsv.gz')
            self.assertEqual(a['rows'],1)
            self.assertEqual(Path(a['file']).read_bytes(),Path(b['file']).read_bytes())
    def test_validate_reuses_recorded_reading_input_and_rejects_tampering(self):
        from types import SimpleNamespace
        from keykey_model.validation import restore_source_inputs
        from keykey_model.logging import digest
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();db=root/'candidate.db';db.write_bytes(b'fixture identity')
            (root/'sources').mkdir();reading_file=root/'sources/readings.tsv';reading_file.write_text('recorded source-derived readings')
            (root/'summary.json').write_text(json.dumps({'sha256':digest(db),'source_build':{'cin_reading_frequencies':{'file':'sources/readings.tsv','sha256':digest(reading_file)}}}))
            env=SimpleNamespace(current=db);restore_source_inputs(env)
            self.assertEqual(env.generated_reading_frequencies,reading_file)
            reading_file.write_text('stale')
            with self.assertRaisesRegex(ValueError,'changed or is missing'):restore_source_inputs(env)
