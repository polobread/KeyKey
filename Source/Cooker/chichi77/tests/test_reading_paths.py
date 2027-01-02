"""Source trust and complete-word recovery behavior; no generated word patches."""
from pathlib import Path
from types import SimpleNamespace
import tempfile,unittest
from keykey_model.readings import query_for_reading as Q
from keykey_model.reading_policy import ReadingPolicy
from keykey_model.reading_paths import valid_paths,ReadingResolver
from keykey_model.training_vocabulary import local_sources

class ReadingPathsTest(unittest.TestCase):
    def setUp(self):
        self.a=Q('ㄐㄧㄚˇ');self.good=Q('ㄧˇ');self.bad=Q('ㄧ')
        self.policy=ReadingPolicy({'specific_allowed':{'甲乙':{'乙':['ㄧˇ']}},
            'constraints':[],'other_senses':{},'other_sense_exceptions':{}},lambda w:False)
        self.vocab={'甲':{self.a:-1},'乙':{self.bad:-1,self.good:-2},
                    '甲乙':{self.a+self.bad:-.1}}

    def test_rejected_long_component_recovers_valid_shorter_path(self):
        paths=valid_paths('甲乙',self.vocab,self.policy,{},1)
        self.assertEqual([(q,parts) for q,parts,_ in paths],[(self.a+self.good,('甲','乙'))])

    def test_context_observation_does_not_override_word_sense(self):
        resolver=ReadingResolver(self.vocab,self.policy,{})
        query,method,parts=resolver.resolve('甲乙',self.a+self.bad)
        self.assertEqual(query,self.a+self.good);self.assertEqual(parts,('甲','乙'))
        self.assertEqual(method,'sense-checked-component-fallback')

    def test_explicit_full_source_reading_remains_protected(self):
        exact={'甲乙':{self.a+self.bad:'reviewed local source'}}
        resolver=ReadingResolver(self.vocab,self.policy,exact)
        self.assertEqual(resolver.resolve('甲乙',self.a+self.bad)[0],self.a+self.bad)

    def test_no_valid_path_is_reported_without_guessing(self):
        self.vocab['乙'].pop(self.good)
        query,method,_=ReadingResolver(self.vocab,self.policy,{}).resolve('甲乙',self.a+self.bad)
        self.assertIsNone(query);self.assertEqual(method,'unresolved-sense-checked-reading')

    def test_valid_long_component_prevents_character_wide_alternatives(self):
        self.vocab['甲乙']={self.a+self.good:-2}
        other=Q('ㄐㄧㄚ');self.vocab['甲'][other]=-1
        paths=valid_paths('甲乙',self.vocab,self.policy,{},8)
        self.assertEqual([q for q,_,_ in paths],[self.a+self.good])

    def test_automatic_statistics_are_not_local_exact_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);mapping=root/'mapping';mapping.write_text('甲 ㄐㄧㄚˇ\n')
            overrides=root/'overrides';overrides.write_text('詞\t注音\n')
            env=SimpleNamespace(config={'raw_lexicon':{'mappings':str(mapping),'reading_overrides':str(overrides)},
                'lexicon_sources':[],'corpus_statistics':{'unigram':'not-a-local-source','bigram':'not-a-local-source'}},
                path=Path,resolve_string=str,source_statistics=SimpleNamespace(ordinary_readings={'甲乙':{self.a+self.bad}}))
            exact=local_sources(env)
            self.assertIn(self.a,exact['甲']);self.assertNotIn('甲乙',exact)

if __name__=='__main__':unittest.main()
