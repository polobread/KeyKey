"""Native export and comparison guards, without official data writes (MIT)."""
import sys,json,tempfile,unittest,importlib.util
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from keykey_model.context_support import mapping,thresholds,compatible
from keykey_model.configuration import load_config
from keykey_model.context_native import runtime_risk
GROUPS=[{"id":"zai","characters":"在再","reading":"ㄗㄞˋ"},{"id":"yi","characters":"以已","reading":"ㄧˇ"}]
class CapabilityTests(unittest.TestCase):
    def test_previous_unsupported_family_is_noop_not_fake_head(self):
        saved={"groups":GROUPS[:1],"radius":4,"thresholds":{"zai":{"confidence":.99,"margin":.95}}}
        self.assertEqual(mapping(saved,GROUPS),{0:0})
        self.assertEqual(thresholds(saved,GROUPS)["yi"]["confidence"],1.01)
        self.assertTrue(compatible(saved,{"groups":GROUPS,"radius":4}))
        with self.assertRaises(ValueError):mapping(saved,[{**GROUPS[0],"characters":"再在"}])
    def test_native_paths_follow_declaring_config(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'base.json').write_text(json.dumps({"context_model":{"native_context":{"crate":"crate","cache_root":"cache"}}}))
            (p/'child').mkdir();(p/'child'/'config.json').write_text(json.dumps({"extends":"../base.json"}))
            c=load_config(p/'child'/'config.json')
            self.assertEqual(c['context_model']['native_context']['crate'],str((p/'crate').resolve()))
    def test_runtime_risk_cannot_use_clean_support_or_accept_unsupported_changes(self):
        cal={"minimum_dev_examples":100,"minimum_dev_per_character":20,"maximum_conditional_false_change_rate":.005}
        reports=[{"events":[{"group":"yi","context":["<MASK>"],"label":"已","before":"以","event":"repair"}]}]
        self.assertFalse(runtime_risk(reports,GROUPS,[],cal)["passed"])
        self.assertTrue(runtime_risk([],GROUPS,[],cal)["passed"])
@unittest.skipUnless(importlib.util.find_spec('torch'),'optional torch')
class ExportTests(unittest.TestCase):
    def test_export_preserves_weights_calibration_groups_and_hash(self):
        import torch
        from keykey_model.context_network import ContextNet
        from keykey_model.context_export import export
        from keykey_model.logging import digest
        m=ContextNet(3,GROUPS,1,embedding=2,channels=2,hidden=4,dropout=0.)
        saved={"format":1,"initialization":"random; no external pretrained weights","dataset_sha256":"a"*64,
               "groups":GROUPS,"radius":1,"vocabulary":["<B>","<UNK>","<MASK>"],
               "network":{"embedding":2,"channels":2,"hidden":4,"dropout":0.},"state_dict":m.state_dict(),
               "inference_bias":[[.1,.2],[.3,.4]],"temperatures":[1.,2.],
               "thresholds":{g['id']:{"confidence":1.01,"margin":1.} for g in GROUPS}}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);torch.save(saved,p/'model.pt');v=export(p/'model.pt',saved,p/'model.json',{"settle":5,"buffer":10})
            data=json.loads((p/'model.json').read_text())
            self.assertEqual(v['sha256'],digest(p/'model.json'))
            self.assertEqual(data['inference_bias'],saved['inference_bias'])
            self.assertEqual(data['temperatures'],saved['temperatures'])
            self.assertEqual(data['thresholds'],saved['thresholds'])
            self.assertEqual(data['weights']['heads.1.weight']['values'],m.heads[1].weight.flatten().tolist())
            self.assertEqual(data['groups'][1]['characters'],'以已')
if __name__=='__main__':unittest.main()
