"""Isolation, grammatical evidence, balancing and native-noise invariants (MIT)."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json, os, sys, unittest
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from keykey_model.context_labels import LabelPolicy
from keykey_model.context_data import runs
from keykey_model.context_metrics import calibrate_snapshots
from keykey_model.readings import query_for_reading as q

GROUPS=[{"id":"de","characters":"的得地","reading":"ㄉㄜ˙","standalone_neutral_alias":True}]
RULES=json.loads((HERE/"rules/context-labels.json").read_text())

class LabelTests(unittest.TestCase):
    def policy(self,word,query):
        return LabelPolicy(SimpleNamespace(words={word:[(query,0)]},max_length=6),GROUPS,RULES)
    def test_full_noun_reading_is_not_relabelled_as_neutral(self):
        policy=self.policy("土地",q("ㄊㄨˇ")+q("ㄉㄧˋ"))
        piece={"start":0,"text":"土地","query":q("ㄊㄨˇ")+q("ㄉㄧˋ")}
        self.assertEqual(policy.label(["土地"],1,piece),(None,"different_lexical_reading"))
    def test_singleton_alternative_alone_is_insufficient(self):
        lex=SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0),(q("ㄉㄜ˙"),-1)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES)
        piece={"start":1,"text":"地","query":q("ㄉㄧˋ")}
        self.assertIsNone(policy.label(["擦","地"],1,piece)[0])
        self.assertIsNone(policy.label(["一塊","地"],2,{"start":2,"text":"地","query":q("ㄉㄧˋ")})[0])
    def test_source_word_interior_is_not_a_particle_even_if_lm_splits_it(self):
        lex=SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0),(q("ㄉㄜ˙"),-1)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES)
        policy.modifiers.add("明顯")
        piece={"start":2,"text":"地","query":q("ㄉㄧˋ")}
        self.assertEqual(policy.label(["明顯","地標"],2,piece),(None,"inside_source_lexical_token"))
    def test_dictionary_name_prefix_does_not_imply_modifier(self):
        lex=SimpleNamespace(words={"太和":[(q("ㄊㄞˋ")+q("ㄏㄜˊ"),0)]})
        policy=LabelPolicy(lex,GROUPS,RULES)
        self.assertFalse(policy.modifier("和"))
        self.assertFalse(policy.modifier("太和"))
    def test_reduplication_is_generic_modifier_evidence(self):
        lex=SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0),(q("ㄉㄜ˙"),-1)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES)
        piece={"start":2,"text":"地","query":q("ㄉㄧˋ")}
        self.assertEqual(policy.label(["慢慢","地","走"],2,piece)[0],"grammar_modifier")
        self.assertIsNone(policy.label(["兩兩","地"],2,piece)[0])
    def test_role_evidence_requires_distinct_training_documents(self):
        policy=LabelPolicy(SimpleNamespace(words={}),GROUPS,RULES)
        article={"id":"one","split":"train","cut":"很 開心。很 開心。很 開心。"}
        policy.learn([article],runs)
        self.assertNotIn("開心",policy.learned["modifiers"])
        policy.learn([{**article,"id":str(i)} for i in range(RULES["minimum_role_documents"])],runs)
        self.assertIn("開心",policy.learned["modifiers"])
        with self.assertRaisesRegex(ValueError,"training split"):
            policy.learn([{**article,"split":"test"}],runs)
    def test_native_calibration_rejects_non_dev(self):
        with self.assertRaisesRegex(ValueError,"development"):
            calibrate_snapshots([{"split":"test"}],[],GROUPS,{})
    def test_native_dev_budget_cannot_trade_extra_harm_for_repairs(self):
        groups=[{"id":"zai","characters":"在再","reading":"ㄗㄞˋ"}]
        rows=[{"split":"dev","novel":True,"group":0,"label":"在","baseline":"在"},
              {"split":"dev","novel":True,"group":0,"label":"在","baseline":"在"},
              {"split":"dev","novel":True,"group":0,"label":"再","baseline":"再"}]
        rows += [{"split":"dev","novel":True,"group":0,"label":"再","baseline":"在"} for _ in range(8)]
        ps=[[.001,.999],[.999,.001],[.001,.999]]+[[.001,.999]]*8
        cfg={"minimum_dev_examples":1,"minimum_dev_per_character":1,"maximum_conditional_false_change_rate":.6,
             "confidence_grid":[.9],"margin_grid":[.5],"harm_cost":5}
        from keykey_model.context_metrics import decision
        open_threshold,_=calibrate_snapshots(rows,ps,groups,cfg)
        self.assertEqual(decision(ps[0],groups[0],open_threshold["zai"]),"再")
        cfg["baseline_dev_harm_budget"]={"zai":{"在":0,"再":0}}
        safe,_=calibrate_snapshots(rows,ps,groups,cfg)
        self.assertIsNone(decision(ps[0],groups[0],safe["zai"]))

    def test_complete_dictionary_adverbial_can_cross_source_boundaries(self):
        lex=SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0),(q("ㄉㄜ˙"),-1)],
                                  "相反地":[(q("ㄒㄧㄤ")+q("ㄈㄢˇ")+q("ㄉㄜ˙"),0)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES)
        self.assertEqual(policy.label(["相反","地"],2,{"start":2,"text":"地","query":q("ㄉㄧˋ")}),
                         ("whole_word_span",None))
    def test_internal_particle_requires_both_independent_sides(self):
        policy=self.policy("地",q("ㄉㄧˋ"))
        policy.modifiers.add("安靜");policy.verbs.add("走路")
        piece={"start":2,"text":"地","query":q("ㄉㄧˋ")}
        self.assertEqual(policy.label(["安靜地走路"],2,piece),("grammar_internal_modifier",None))
        self.assertIsNone(policy.label(["安靜地帳冊"],2,piece)[0])
        self.assertIsNone(policy.label(["客戶地走路"],2,piece)[0])
        self.assertIsNone(policy.label(["安靜","地走路"],2,piece)[0])
    def test_fused_noun_prefix_veto_survives_modifier_evidence(self):
        lex=SimpleNamespace(words={"地":[(q("ㄉㄧˋ"),0)],
                                  "土地":[(q("ㄊㄨˇ")+q("ㄉㄧˋ"),0)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES);policy.modifiers.add("土");policy.verbs.add("管理")
        self.assertEqual(policy.label(["土地管理"],1,{"start":1,"text":"地","query":q("ㄉㄧˋ")}),
                         (None,"different_lexical_reading"))
    def test_internal_complement_is_generic_and_preserves_other_sense(self):
        lex=SimpleNamespace(words={"得":[(q("ㄉㄜˊ"),0),(q("ㄉㄜ˙"),-1)],
                                  "取得":[(q("ㄑㄩˇ")+q("ㄉㄜˊ"),0)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES);policy.verbs.update(["跑","取"]);policy.modifiers.add("快")
        piece={"start":1,"text":"得","query":q("ㄉㄜˊ")}
        self.assertEqual(policy.label(["跑得快"],1,piece),("grammar_internal_complement",None))
        self.assertEqual(policy.label(["取得快"],1,piece),(None,"different_lexical_reading"))
    def test_cross_token_lexical_sense_does_not_veto_supported_complement(self):
        lex=SimpleNamespace(words={"得":[(q("ㄉㄜˊ"),0),(q("ㄉㄜ˙"),-1)],
                                  "拍得":[(q("ㄆㄞ")+q("ㄉㄜˊ"),0)]},max_length=6)
        policy=LabelPolicy(lex,GROUPS,RULES);policy.verbs.add("拍");policy.modifiers.add("很亮")
        self.assertEqual(policy.label(["拍","得","很亮"],1,{"start":1,"text":"得","query":q("ㄉㄜˊ")}),
                         ("grammar_complement",None))
        self.assertIsNone(policy.label(["拍得","照片"],1,{"start":0,"text":"拍得","query":q("ㄆㄞ")+q("ㄉㄜˊ")})[0])

    def test_missing_character_support_keeps_entire_family_disabled(self):
        from keykey_model.context_metrics import decision
        rows=[{"split":"dev","novel":True,"group":0,"label":c,"baseline":c}
              for c in "的得" for _ in range(100)]
        ps=[[.999,.0005,.0005] if r["label"]=="的" else [.0005,.999,.0005] for r in rows]
        cfg={"minimum_dev_examples":100,"minimum_dev_per_character":20,
             "maximum_conditional_false_change_rate":.005,"confidence_grid":[.9],"margin_grid":[.5]}
        thresholds,_=calibrate_snapshots(rows,ps,GROUPS,cfg)
        self.assertIsNone(decision([.999,.0005,.0005],GROUPS[0],thresholds["de"]))

    def test_fused_manner_frame_needs_degree_evidence_and_distinct_documents(self):
        lex=SimpleNamespace(words={"準確":[],"工作":[]})
        policy=LabelPolicy(lex,GROUPS,RULES)
        article=lambda i,cut:{"id":i,"split":"train","cut":cut}
        policy.learn([article("one","很準確。"),article("two","準確的 方式。工作的 方式。")],runs)
        self.assertIn("準確",policy.modifiers)
        self.assertNotIn("工作",policy.modifiers)
        self.assertEqual(policy.learned["compositional_roles"]["準確"]["distinct_documents"],2)
        policy=LabelPolicy(lex,GROUPS,RULES)
        policy.learn([article("one","很準確。準確的 方式。準確的 方式。")],runs)
        self.assertNotIn("準確",policy.modifiers)
    def test_new_degree_roles_do_not_split_known_place_names(self):
        lex=SimpleNamespace(words={"太原":[],"原":[]})
        policy=LabelPolicy(lex,GROUPS,RULES)
        policy.learn([{"id":str(i),"split":"train","cut":"太原。"} for i in range(3)],runs)
        self.assertNotIn("原",policy.modifiers)
    def test_comparative_and_aabb_require_licensed_stem(self):
        policy=LabelPolicy(SimpleNamespace(words={}),GROUPS,RULES)
        policy.modifiers.update(["準確","清楚"])
        self.assertTrue(policy.modifier("更準確"));self.assertTrue(policy.modifier("清清楚楚"))
        self.assertFalse(policy.modifier("更出發"));self.assertFalse(policy.modifier("三三兩兩"))
    def test_unknown_initial_noun_stays_blocked_even_with_verb_suffix(self):
        policy=self.policy("地",q("ㄉㄧˋ"));policy.modifiers.add("完整");policy.verbs.add("標")
        self.assertEqual(policy.label(["完整","地標"],2,{"start":2,"text":"地","query":q("ㄉㄧˋ")}),
                         (None,"inside_source_lexical_token"))
    def test_reading_control_is_not_training_or_safety_support(self):
        from keykey_model.context_noise import combine
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError,"outside"):
                combine([], [{"view":"reading_control"}],Path(temporary))
        with self.assertRaisesRegex(ValueError,"controls"):
            calibrate_snapshots([{"split":"dev","view":"reading_control"}],[],GROUPS,{})
    def test_original_reading_control_captures_other_reading_without_safety(self):
        from keykey_model.context_noise import snapshots
        text="穩定地改善"
        class Fake:
            def __init__(self,*a):self.qs=[]
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def call(self,command,argument=""):
                if command=="reset":self.qs=[]
                elif command=="insert":self.qs.append(argument)
                visible=list(text[:len(self.qs)])
                if len(visible)>2:visible[2]="的" if self.qs[2]==q("ㄉㄜ˙") else "地"
                return {"text":"".join(visible),"segments":[{"length":1}],"popped":""}
        original=[q("ㄨㄣˇ"),q("ㄉㄧㄥˋ"),q("ㄉㄧˋ"),q("ㄍㄞˇ"),q("ㄕㄢˋ")]
        normalized=list(original);normalized[2]=q("ㄉㄜ˙")
        doc={"article":"dev-one","source":"fixture","split":"dev","runs":[{"run":0,"text":text,
             "queries":normalized,"source_queries":original,"deferred":[],
             "targets":{"2":{"group":0,"reading_evidence":"grammar_modifier","sample_weight":.7}}}]}
        with patch.dict(os.environ),patch("keykey_model.context_noise.Engine",Fake):
            normal=snapshots(doc,"fake","fake.db",GROUPS,4,{"settle":5,"buffer":10})
            outcomes=[]
            control=snapshots(doc,"fake","fake.db",GROUPS,4,{"settle":5,"buffer":10},"dictionary_control",outcomes)
        self.assertEqual(normal[0]["baseline"],"的");self.assertEqual(control[0]["baseline"],"地")
        self.assertEqual(control[0]["view"],"reading_control")
        self.assertEqual(control[0]["sample_weight"],0);self.assertFalse(control[0]["shadow_eligible"])
        self.assertEqual(outcomes[0]["status"],"captured")
    def test_reference_review_accounts_for_entire_training_cohort_only(self):
        from keykey_model.context_diagnostics import review_reference
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);ref=root/"ref";ref.mkdir();out=root/"out";out.mkdir()
            fixture=lambda pos,split:{"article":split,"run":0,"position":pos,"split":split,
                "character":"地","evidence":None,"deferred":"unresolved_particle_or_noun"}
            old=[fixture(0,"train"),fixture(1,"train"),fixture(2,"test")]
            (ref/"label-decisions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in old))
            now=[{**old[0],"evidence":"grammar_modifier","deferred":None},old[1]]
            cfg={"context_model":{"audit_reference_run":str(ref),"diagnostics":{"review_reasons":["unresolved_particle_or_noun"]}}}
            result=review_reference(cfg,now,out,SimpleNamespace(emit=lambda *a:None))
            self.assertEqual(result["candidates"],2)
            self.assertEqual(result["results"],{"accepted":1,"deferred":1})
            with self.assertRaisesRegex(ValueError,"aligns"):
                review_reference(cfg,now[:1],out,SimpleNamespace(emit=lambda *a:None))
    def test_funnel_counts_unique_position_and_exposes_novel_filter(self):
        from keykey_model.context_diagnostics import funnel
        import tempfile
        context=["<B>","相","反","<MASK>","<B>"]
        d=lambda a:{"article":a,"split":a,"run":0,"position":0,"group":0,"character":"地","evidence":"whole_word","deferred":None}
        rs=[]
        for split in ("train","dev"):
            for view in ("clean","noisy"):
                rs.append({"article":split,"split":split,"run":0,"position":0,"label":"地","group":0,
                           "view":view,"context":context,"baseline":"地","shadow_eligible":True,
                           "novel":False,"entered":3,"offset":0})
        with tempfile.TemporaryDirectory() as temporary:
            out=Path(temporary)
            (out/"label-decisions.jsonl").write_text("".join(json.dumps(d(s))+"\n" for s in ("train","dev")))
            cfg={"context_model":{"groups":GROUPS,"diagnostics":{"enabled":True}}}
            funnel(cfg,out,rs,SimpleNamespace(emit=lambda *a:None))
            summary=json.loads((out/"evaluation-funnel.json").read_text())["by_split_character"]["dev:地"]
            self.assertEqual(summary["native_correct_all"],1)
            self.assertEqual(summary.get("native_correct_novel",0),0)
            records=[json.loads(l) for l in (out/"evaluation-funnel.jsonl").read_text().splitlines()]
            self.assertEqual(records[1]["training_matching_positions"],1)
            with self.assertRaisesRegex(ValueError,"controls"):
                funnel(cfg,out,[{"view":"reading_control"}],SimpleNamespace())
    def test_reading_metadata_and_risk_direction_are_explicit(self):
        from keykey_model.context_diagnostics import reading_record
        from keykey_model.context_metrics import shadow_metrics
        provenance=reading_record(q("ㄉㄧˋ"),q("ㄉㄜ˙"),GROUPS[0],"grammar_modifier")
        self.assertEqual(provenance["original_reading"],"ㄉㄧˋ")
        self.assertEqual(provenance["normalized_reading"],"ㄉㄜ˙")
        unsupported=reading_record(q("ㄉㄧˋ"),q("ㄉㄧˋ"),GROUPS[0],None)
        self.assertEqual(unsupported["origin"],"dictionary_inferred_only")
        self.assertIsNone(unsupported["normalized_reading"])
        self.assertFalse(unsupported["normalization_applied"])
        self.assertEqual(reading_record(None,None,GROUPS[0],None)["origin"],"unreadable")
        rows=[{"group":0,"label":"的","baseline":"的"},{"group":0,"label":"地","baseline":"的"}]
        m=shadow_metrics(rows,[[.001,.001,.998]]*2,GROUPS,{"de":{"confidence":.9,"margin":.5}})
        self.assertEqual((m["repair"],m["harm"]),(1,1))
        self.assertEqual({r["event"] for r in m["transitions"]},{"harm","repair"})

    def test_verified_noise_cache_rejects_changed_data(self):
        import tempfile,shutil
        from hashlib import sha256
        from keykey_model.context_noise import cached
        import keykey_model.context_noise as module
        digest=lambda p:sha256(Path(p).read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);cache=root/"cache";cache.mkdir();out=root/"out";out.mkdir()
            source=Path(module.__file__)
            shutil.copyfile(source,cache/"noise-generator.py")
            data='{"split":"train","view":"noisy"}\n'
            (cache/"dataset.jsonl").write_text(data)
            identity={"documents_sha256":"documents","engine_sha256":"engine","database_sha256":"db",
                      "policy":{},"groups":[],"radius":4,"label_rules_sha256":"rules","generator_sha256":digest(source)}
            (cache/"noise-summary.json").write_text(json.dumps({"identity":identity,"examples":{"train":1},"seconds":1}))
            receipt={"dataset_sha256":digest(cache/"dataset.jsonl"),
                     "context_data_sha256":digest(source.with_name("context_data.py")),
                     "replay_sha256":digest(source.with_name("replay.py"))}
            (cache/"noise-cache-receipt.json").write_text(json.dumps(receipt))
            log=SimpleNamespace(emit=lambda *a:None)
            rows,summary=cached({"context_model":{"noise_cache":str(cache)}},out,log,identity)
            self.assertEqual(len(rows),1)
            (cache/"dataset.jsonl").write_text(data+"{}\n")
            with self.assertRaisesRegex(ValueError,"dataset changed"):
                cached({"context_model":{"noise_cache":str(cache)}},out,log,identity)

    def test_native_noise_keeps_real_errors_and_no_future_text(self):
        from keykey_model.context_noise import snapshots
        target="在家架電腦做事"
        visible="在加價電惱做事"
        groups=[{"id":"zai","characters":"在再","reading":"ㄗㄞˋ"}]
        class Fake:
            def __init__(self,*a):self.n=0
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def call(self,command,argument=""):
                if command=="reset":self.n=0
                elif command=="insert":self.n+=1
                return {"text":visible[:self.n],"segments":[{"length":1}],"popped":""}
        article={"article":"train-one","source":"fixture","split":"train","runs":[
            {"run":0,"text":target,"queries":[q("ㄗㄞˋ")]+[q("ㄐㄧㄚ")]*(len(target)-1),
             "targets":{"0":{"group":0,"reading_evidence":"preferred","sample_weight":1}},"deferred":[]}]}
        with patch.dict(os.environ),patch("keykey_model.context_noise.Engine",Fake):
            rows=snapshots(article,"fake","fake.db",groups,4,{"settle":5,"buffer":10})
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["entered"],5)
        self.assertIn("加",rows[0]["context"])
        self.assertNotIn("家",rows[0]["context"])
        self.assertNotIn("做",rows[0]["context"])
        self.assertGreater(rows[0]["context_errors"],0)

class OptionalTorchTests(unittest.TestCase):
    def calibration_fixture(self):
        try:
            import torch
            from keykey_model.context_calibration import fit
        except ImportError:self.skipTest("optional ML dependencies absent")
        groups=[{"id":"de","characters":"的得地"}]
        rows=[{"split":"dev","view":view,"group":0,"label":char}
              for view in ("clean","noisy") for char in "的得地"]
        logits=torch.tensor([[5.,0.,0.],[0.,2.,0.],[0.,0.,2.]]*2)
        return torch,fit,groups,rows,logits
    def test_prior_fit_protects_every_character_in_each_view(self):
        torch,fit,groups,rows,logits=self.calibration_fixture()
        result=fit(logits,torch.zeros(6,dtype=torch.long),torch.tensor([0,1,2]*2),rows,groups,
                   [[-4.,0.,4.]],{"prior_scales":[0.,.5,1.],"temperatures":[1.,2.]})
        for value in result["groups"]["de"]["selected"]["correct_by_view_character"].values():
            self.assertGreaterEqual(value["calibrated"],value["raw"])
        self.assertEqual(result["prior_scales"],[0.])
        self.assertTrue(any(not r["allowed"] for r in result["groups"]["de"]["trials"]))
    def test_probability_fit_rejects_test_or_nonfinite_logits(self):
        torch,fit,groups,rows,logits=self.calibration_fixture()
        args=(torch.zeros(6,dtype=torch.long),torch.tensor([0,1,2]*2))
        spec={"prior_scales":[0.],"temperatures":[1.]}
        with self.assertRaisesRegex(ValueError,"development"):
            fit(logits,*args,[{**r,"split":"test"} for r in rows],groups,[[0.,0.,0.]],spec)
        logits[0,0]=float("nan")
        with self.assertRaisesRegex(ValueError,"Non-finite"):
            fit(logits,*args,rows,groups,[[0.,0.,0.]],spec)
    def test_probability_grid_always_contains_identity_fallback(self):
        self.calibration_fixture()
        from keykey_model.context_calibration import validate_spec
        for spec in ({"prior_scales":[1.],"temperatures":[1.]},
                     {"prior_scales":[0.],"temperatures":[2.]},
                     {"prior_scales":[0.,float("inf")],"temperatures":[1.]}):
            with self.assertRaises(ValueError):validate_spec(spec)
    def test_calibrated_checkpoint_preserves_tensors_and_inference(self):
        torch,fit,groups,rows,logits=self.calibration_fixture()
        import tempfile
        from keykey_model.context_network import ContextNet,load_checkpoint,infer_logits
        from keykey_model.context_calibration import attach
        model=ContextNet(4,groups,1,embedding=4,channels=4,hidden=8,dropout=0)
        model.eval();before={k:v.clone() for k,v in model.state_dict().items()}
        result=fit(logits,torch.zeros(6,dtype=torch.long),torch.tensor([0,1,2]*2),rows,groups,
                   [[-4.,0.,4.]],{"prior_scales":[0.,1.],"temperatures":[1.,2.]})
        attach(model,result)
        x=torch.tensor([[0,2,3]]);g=torch.tensor([0])
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/"model.pt"
            torch.save({"vocabulary":["<B>","<UNK>","<MASK>","我"],"groups":groups,"radius":1,
                        "network":{"embedding":4,"channels":4,"hidden":8,"dropout":0},
                        "state_dict":model.state_dict(),"inference_bias":result["inference_bias"],
                        "temperatures":result["temperatures"]},path)
            restored,_=load_checkpoint(path)
            torch.testing.assert_close(infer_logits(model,x,g),infer_logits(restored,x,g))
        self.assertTrue(all(torch.equal(before[k],v) for k,v in model.state_dict().items()))

    def test_balancing_uses_unique_clean_training_and_has_ratio_cap(self):
        try:
            from keykey_model.context_train import class_weights,macro_loss
        except ImportError:
            self.skipTest("optional ML dependencies absent")
        groups=[{"id":"zai","characters":"在再","reading":"ㄗㄞˋ"}]
        rows=[{"split":"train","view":"clean","group":0,"label":"在"} for _ in range(100)]
        rows += [{"split":"train","view":"clean","group":0,"label":"再"}]
        rows += [{"split":"test","view":"clean","group":0,"label":"再"} for _ in range(500)]
        rows += [{"split":"train","view":"noisy","group":0,"label":"再"} for _ in range(500)]
        weights,counts=class_weights(rows,groups,{"maximum_weight":4,"power":1})
        self.assertEqual(counts["zai"],{"在":100,"再":1})
        self.assertLessEqual(weights[0][1]/weights[0][0],4)
        self.assertEqual(macro_loss([0,0,9],[{"group":0,"label":"在"}]*2+[{"group":0,"label":"再"}]),4.5)

if __name__=="__main__":unittest.main()
