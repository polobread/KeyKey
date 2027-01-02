"""Shared-character typed-reading routing and source/simulation guards (MIT)."""
import sys,json,unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from keykey_model.context_groups import FamilyIndex,alternate_runs
from keykey_model.context_labels import LabelPolicy
from keykey_model.context_metrics import calibrate_snapshots
from keykey_model.context_support import mapping,thresholds
from keykey_model.readings import query_for_reading as q
GROUPS=[{'id':'de','characters':'的得','reading':'ㄉㄜ˙'},{'id':'di','characters':'的地','reading':'ㄉㄧˋ'}]
class ReadingPairTests(unittest.TestCase):
    def test_shared_character_routes_by_query(self):
        index=FamilyIndex(GROUPS)
        self.assertEqual(index[q('ㄉㄜ˙'),'的'],0);self.assertEqual(index[q('ㄉㄧˋ'),'的'],1)
        self.assertNotIn((q('ㄉㄜ˙'),'地'),index);self.assertNotIn((q('ㄉㄧˋ'),'得'),index)
        self.assertEqual(index.source_candidates('的',q('ㄉㄧˊ')),[])
        with self.assertRaises(ValueError):FamilyIndex(GROUPS+[{'id':'duplicate','characters':'其他','reading':'ㄉㄧˋ'}])
    def test_source_token_reading_does_not_borrow_previous_word_tail(self):
        lex=SimpleNamespace(words={},segment=lambda text:[{'start':0,'text':text,'query':q('ㄉㄜ˙')}])
        policy=LabelPolicy(lex,GROUPS,{'evidence_weights':{}})
        initial={'start':2,'text':'端的','query':q('ㄉㄨㄢ')+q('ㄉㄧˋ')}
        result=policy.source_aligned_piece(['服務端','的','連線'],3,initial)
        self.assertEqual(result,{'start':3,'text':'的','query':q('ㄉㄜ˙')})
        index=FamilyIndex(GROUPS);self.assertEqual(index.source_candidates('的',result['query']),[0])
    def test_complete_source_token_keeps_lexical_di_reading(self):
        query=q('ㄇㄨˋ')+q('ㄉㄧˋ')+q('ㄉㄧˋ')
        lex=SimpleNamespace(words={},segment=lambda text:[{'start':0,'text':text,'query':query}])
        policy=LabelPolicy(lex,GROUPS,{'evidence_weights':{}})
        result=policy.source_aligned_piece(['目的地'],1,{'start':0,'text':'目的地','query':query})
        self.assertEqual(result['query'],query)
        self.assertEqual(FamilyIndex(GROUPS).source_candidates('的',query[2:4]),[1])
    def test_other_reading_family_is_still_a_native_negative(self):
        index=FamilyIndex(GROUPS)
        self.assertEqual(index.deferred_positions('地',[q('ㄉㄜ˙')],{}),[])
        self.assertEqual(index.deferred_positions('得',[q('ㄉㄜˊ')],{}),[0])
    def test_ground_truth_geographical_di_is_not_a_de_particle(self):
        reading=q('ㄊㄨˇ')+q('ㄉㄧˋ');lex=SimpleNamespace(words={'土地':[(reading,0)]})
        policy=LabelPolicy(lex,GROUPS,{'evidence_weights':{}})
        piece={'start':0,'text':'土地','query':reading}
        self.assertEqual(policy.label(['土地'],1,piece),('whole_word',None))
    def test_alternate_queries_preserve_source_words_and_unshared_positions(self):
        queries=[q('ㄉㄜ˙'),q('ㄉㄜ˙'),q('ㄉㄧˋ')]
        original={'run':3,'text':'的得地','queries':queries,'source_queries':queries.copy(),
                  'targets':{str(i):{'group':g,'sample_weight':1.,'reading_evidence':'whole_word'} for i,g in enumerate([0,0,1])},'deferred':[]}
        before=deepcopy(original)
        name,runs=alternate_runs([original],GROUPS,FamilyIndex(GROUPS))[0];view=runs[0]
        self.assertEqual(original,before);self.assertEqual(view['text'],'的得地');self.assertEqual(view['source_queries'],queries)
        self.assertEqual(view['queries'],[q('ㄉㄧˋ'),q('ㄉㄜ˙'),q('ㄉㄧˋ')]);self.assertEqual(set(view['targets']),{'0'})
        self.assertEqual(view['targets']['0']['group'],1);self.assertTrue(view['targets']['0']['reading']['input_simulated'])
    def test_inactive_legacy_family_cannot_be_reinterpreted_as_new_pair(self):
        old={'groups':[{'id':'de','characters':'的得地','reading':'ㄉㄜ˙'}],
             'thresholds':{'de':{'confidence':1.01,'margin':1.}},'radius':4}
        self.assertEqual(mapping(old,GROUPS),{});self.assertEqual(thresholds(old,GROUPS)['de']['confidence'],1.01)
        old['thresholds']['de']['confidence']=.99
        with self.assertRaises(ValueError):mapping(old,GROUPS)
    def test_synthetic_correct_cases_cannot_dilute_source_harm(self):
        rows=[{'group':0,'label':'的','baseline':'的','novel':True,'split':'dev','view':'noisy','input_view':'source'}]
        rows +=[{'group':0,'label':'的','baseline':'的','novel':True,'split':'dev','view':'noisy','input_view':'reading-confusion-1'} for _ in range(1000)]
        rows +=[{'group':0,'label':'得','baseline':'得','novel':True,'split':'dev','view':'noisy','input_view':'source'} for _ in range(20)]
        ps=[[.001,.999]]+[[.999,.001]]*1000+[[.001,.999]]*20
        config={'minimum_dev_examples':100,'minimum_dev_per_character':20,'maximum_conditional_false_change_rate':.005,'confidence_grid':[.9],'margin_grid':[.5]}
        thresholds,report=calibrate_snapshots(rows,ps,GROUPS[:1],config)
        self.assertGreater(thresholds['de']['confidence'],1)
        self.assertTrue(any(any(f['kind']=='input_view_risk_limit' for f in t['failure_reasons']) for t in report['families']['de']['trials']))
if __name__=='__main__':unittest.main()
