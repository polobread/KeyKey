"""Context experiment invariants; no production data or pretrained weights (MIT)."""
from pathlib import Path
import importlib.util, json, subprocess, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from keykey_model.context_data import family_index, document_split, runs, window, signature, eligible_positions
from keykey_model.context_metrics import calibrate, decision, shadow_metrics
from keykey_model.configuration import load_config
from keykey_model.readings import query_for_reading as q

GROUPS = [{"id": "zai", "characters": "在再", "reading": "ㄗㄞˋ"}]


class ContextTests(unittest.TestCase):
    def test_window_masks_center_and_has_no_unavailable_future(self):
        self.assertEqual(window("我在家", 1, 2), ["<B>", "我", "<MASK>", "家", "<B>"])
        self.assertEqual(window("我再家", 1, 2), window("我在家", 1, 2))
        self.assertNotIn("家", window("我在", 1, 2))

    def test_split_is_document_based_stable_and_seeded(self):
        self.assertEqual(document_split("相同文章", 7, [.8,.1,.1]), document_split("相同文章", 7, [.8,.1,.1]))
        parts = [document_split(str(i), 7, [.8,.1,.1]) for i in range(200)]
        self.assertEqual(set(parts), {"train", "dev", "test"})

    def test_exclusion_does_not_bridge_names_or_mixed_company_words(self):
        self.assertEqual(list(runs("今天〖姓名〗在 家。OpenAI公司 在 台灣")), [["今天"], ["在","家"], ["在","台灣"]])

    def test_reading_uses_whole_word_not_other_character_sense(self):
        from types import SimpleNamespace
        from collections import Counter
        groups = [{"id": "de", "characters": "的得地", "reading": "ㄉㄜ˙", "standalone_neutral_alias": True}]
        lex = SimpleNamespace(words={"土地": [(q("ㄊㄨˇ")+q("ㄉㄧˋ"), 0)]},
                              segment=lambda text: [{"text": text, "start": 0, "query": q("ㄊㄨˇ")+q("ㄉㄧˋ")}])
        counts = Counter()
        self.assertEqual(eligible_positions(["土地"], lex, groups, family_index(groups), counts), [])
        self.assertEqual(counts["deferred_reading:地"], 1)

    def test_neutral_singleton_is_weak_evidence_and_never_overrides_full_word(self):
        from types import SimpleNamespace
        from collections import Counter
        groups = [{"id":"de","characters":"的得地","reading":"ㄉㄜ˙","standalone_neutral_alias":True}]
        lex = SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0),(q("ㄉㄜ˙"),-1)]},
                              segment=lambda text:[{"start":0,"text":"地","query":q("ㄉㄧˋ")}])
        counts = Counter()
        rows = eligible_positions(["地"],lex,groups,family_index(groups),counts)
        self.assertEqual(rows,[(0,0,"weak_standalone_neutral_alias")])
        self.assertEqual(counts["weak_neutral_alias:地"],1)

    def test_calibration_does_not_hide_rare_character_harm_in_majority(self):
        groups = [{"id":"de","characters":"的得地","reading":"ㄉㄜ˙"}]
        rows = [{"group":0,"label":"的","novel":True} for _ in range(1000)]
        rows += [{"group":0,"label":"得","novel":True},{"group":0,"label":"地","novel":True}]
        ps = [[.9999,.00005,.00005] for _ in range(1002)]
        cfg = {"assumed_initial_error_rate":.05,"maximum_conditional_false_change_rate":.005,
               "minimum_dev_examples":1,"minimum_dev_per_character":1,
               "confidence_grid":[.99],"margin_grid":[.9]}
        thresholds, _ = calibrate(rows,ps,groups,cfg)
        self.assertIsNone(decision(ps[0],groups[0],thresholds["de"]))

    def test_overlapping_families_fail(self):
        with self.assertRaises(ValueError):
            family_index(GROUPS+[{**GROUPS[0], "id":"other"}])

    def test_calibration_uses_only_novel_dev_and_can_fail_closed(self):
        rows = [{"group":0,"label":"在","novel":True}, {"group":0,"label":"再","novel":False}]
        probs = [[.999,.001],[.999,.001]]
        cfg = {"assumed_initial_error_rate":.05,"maximum_conditional_false_change_rate":0,
               "minimum_dev_examples":1,"confidence_grid":[.99],"margin_grid":[.9]}
        thresholds, report = calibrate(rows, probs, GROUPS, cfg)
        self.assertEqual(report["families"]["zai"]["novel_dev_examples"], 1)
        self.assertEqual(decision([.999,.001], GROUPS[0], thresholds["zai"]), "在")
        thresholds, _ = calibrate(rows[:1], [[.001,.999]], GROUPS, cfg)
        self.assertIsNone(decision([.001,.999], GROUPS[0], thresholds["zai"]))

    def test_shadow_counts_harm_and_repairs_separately(self):
        rows = [{"group":0,"label":"再","baseline":"在"}, {"group":0,"label":"在","baseline":"在"}]
        m = shadow_metrics(rows, [[.001,.999],[.001,.999]], GROUPS, {"zai":{"confidence":.99,"margin":.9}})
        self.assertEqual((m["repair"],m["harm"],m["net_correct_characters"]), (1,1,0))
        self.assertEqual(m["false_change_rate_among_initially_correct"], 1)

    def test_context_paths_preserve_inherited_origin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/"base").mkdir()
            (root/"base/config.json").write_text(json.dumps({"context_model":{"source_corpus":"data","audit_reference_run":"prior"}}))
            (root/"child.json").write_text(json.dumps({"extends":"base/config.json","context_model":{"input_run":"run","prior_reference_run":"prior"}}))
            cfg = load_config(root/"child.json")["context_model"]
            self.assertEqual(cfg["source_corpus"], str((root/"base/data").resolve()))
            self.assertEqual(cfg["audit_reference_run"], str((root/"base/prior").resolve()))
            self.assertEqual(cfg["input_run"], str((root/"run").resolve()))
            self.assertEqual(cfg["prior_reference_run"], str((root/"prior").resolve()))

    def test_shadow_observer_preserves_replay_and_does_not_read_later_input(self):
        from unittest.mock import patch
        from keykey_model import replay
        from keykey_model.context_shadow import observe
        for lead in "在載":  # Third homophone must not disappear from evaluation.
            target = lead+"這裡我們生活"
            queries = [q("ㄗㄞˋ")]*len(target)
            document = [{"text":target,"queries":queries,"han":True,"record":0}]
            class FakeEngine:
                def __init__(self, database):
                    self.n = 0
                    self.fixed = False
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def call(self, command, argument=""):
                    if command == "reset":
                        self.n = 0
                        self.fixed = False
                    elif command == "insert": self.n += 1
                    elif command == "candidates":
                        return [{"start":0,"length":1,"text":lead,"query":queries[0]}]
                    elif command == "select": self.fixed = True
                    text = (lead if self.fixed else "再")+target[1:self.n] if self.n else ""
                    return {"text":text,"segments":[{"start":0,"length":len(text),"text":text}],"popped":""}
            policy = replay.Policy()
            with patch.object(replay,"Engine",FakeEngine):
                direct = replay.evaluate(document,Path("unused.db"),policy)
                observed, rows, _ = observe(document,Path("unused.db"),policy,{(0,1)},GROUPS,4,barriers=set())
                self.assertIs(replay.Engine,FakeEngine)
            self.assertEqual(direct,observed)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["entered"],5)
            self.assertEqual(rows[0]["label"],lead)
            self.assertNotIn("生",rows[0]["context"])
            self.assertIn("這",rows[0]["context"])
            self.assertEqual(rows[0]["baseline"],"再")

    def test_regular_entry_does_not_import_torch(self):
        code = "import sys;sys.path.insert(0,sys.argv[1]);import build;assert 'torch' not in sys.modules"
        subprocess.run([sys.executable,"-B","-c",code,str(HERE)], check=True)

    @unittest.skipUnless(importlib.util.find_spec("torch"), "optional context dependencies absent")
    def test_network_checkpoint_roundtrip_and_masked_group_outputs(self):
        import torch
        from keykey_model.context_network import ContextNet, encode, load_checkpoint
        model = ContextNet(4, GROUPS, 1, embedding=4,channels=4,hidden=8,dropout=0)
        x,g,y = encode([{"context":["我","<MASK>","<B>"],"group":0,"label":"再"}],
                       ["<B>","<UNK>","<MASK>","我"],GROUPS)
        model.eval()
        a = model(x,g)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/"model.pt"
            torch.save({"vocabulary":["<B>","<UNK>","<MASK>","我"],"groups":GROUPS,"radius":1,
                        "network":{"embedding":4,"channels":4,"hidden":8,"dropout":0},
                        "state_dict":model.state_dict()},path)
            restored, _ = load_checkpoint(path)
            torch.testing.assert_close(a, restored(x,g))


if __name__ == "__main__":
    unittest.main()
