"""One-shot balanced/denoised ablation with frozen development-only selection (MIT)."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from collections import Counter
import json, os, shutil, subprocess, sys
from .logging import digest
from .context_data import prepare
from .context_noise import generate, combine, generate_controls
from .context_diagnostics import funnel,reliability
from .context_metrics import classify, shadow_metrics, wilson_upper
from .context_support import predict, thresholds, compatible, mapping


def write(output,name,value):
    (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n")


def key(row):
    return row["article"],row["run"],row["position"],row["group"]


def holdout(model,saved,rows,legacy_keys,groups=None):
    from .context_network import probabilities
    groups = groups or saved["groups"]
    supported=mapping(saved,groups)
    coverage={"supported_groups":[groups[i]["id"] for i in supported],
              "unsupported_groups":[g["id"] for i,g in enumerate(groups) if i not in supported]}
    rows=[r for r in rows if r["group"] in supported]
    limits=thresholds(saved,groups)
    clean = [r for r in rows if r["split"]=="test" and r.get("view","clean")=="clean"]
    ps = predict(model,clean,saved,groups)
    subset = lambda predicate:classify([r for r,p in zip(clean,ps) if predicate(r)],
                                       [p for r,p in zip(clean,ps) if predicate(r)],groups)
    noisy = [r for r in rows if r["split"]=="test" and r.get("view")=="noisy" and r["shadow_eligible"]]
    result = {"all":classify(clean,ps,groups),"novel_contexts":subset(lambda r:r["novel"]),
              "legacy_intersection":subset(lambda r:key(r) in legacy_keys),
              "by_source":{source:subset(lambda r:r["source"]==source) for source in sorted({r["source"] for r in clean})},
              "by_reading_evidence":{e:subset(lambda r:r["reading_evidence"]==e) for e in sorted({r["reading_evidence"] for r in clean})},
              "classification_reliability":reliability(clean,ps,groups),
              "noisy_native":shadow_metrics(noisy,predict(model,noisy,saved,groups),groups,limits)}
    result["noisy_native"].pop("changes")
    for name,predicate in [("noisy_native_novel",lambda r:r["novel"]),
                           ("noisy_neighbors",lambda r:r["context_errors"]>0),("clean_neighbors",lambda r:r["context_errors"]==0)]:
        rs = [r for r in noisy if predicate(r)]
        metric = shadow_metrics(rs,predict(model,rs,saved,groups),groups,limits)
        metric.pop("changes")
        result[name] = metric
    result["unchanged_common_groups"]=subset(lambda r:groups[r["group"]]["id"] in ("zai","xin","jiu"))
    result["coverage"]=coverage
    return result


def development_rank(training):
    repair=harm=wrong=0
    for family in training["calibration"]["families"].values():
        selected = family["selected"]
        record = next((r for r in family["trials"] if r["threshold"]==selected),None)
        if record:
            repair+=record["repair"];harm+=record["harm"];wrong+=record["wrong_change"]
    costs = training["calibration"]["config"]
    utility = repair-costs.get("harm_cost",5)*harm-costs.get("wrong_change_cost",1)*wrong
    return utility,-harm,-training["selection_loss"]


def run(args, config, cooker, output, log):
    from .native_engine import prepare as prepare_engine
    from .context_train import train, recalibrate
    from .context_network import load_checkpoint, probabilities
    from .context_shadow import regression
    cfg=config["context_model"]
    repo=Path(cooker).parents[2]
    env=SimpleNamespace(config=config,output=output,log=log,repo=repo,
                        engine=Path(args.engine or config.get("runtime",{}).get("engine")) if (args.engine or config.get("runtime",{}).get("engine")) else None,
                        path=lambda p:Path(p),
                        write_json=lambda n,v:write(output,n,v))
    log.stage="native-prerequisite"
    prepare_engine(env)
    log.stage="labelled-dataset"
    clean,data_summary=prepare(config,output,log)
    log.stage="native-training-contexts"
    noisy,noise_summary=generate(config,output,log,env.engine)
    rows=combine(clean,noisy,output)
    dataset=output/"dataset.jsonl"
    dataset_sha=digest(dataset)
    data_summary["novel_contexts"] = dict(Counter(r["split"] for r in rows if r["novel"]))
    data_summary["novel_views"] = dict(Counter(r["view"]+":"+r["split"] for r in rows if r["novel"]))
    data_summary.update(total_views=len(rows),view_counts=dict(Counter(r["view"]+":"+r["split"] for r in rows)),
                        noise=noise_summary)
    log.stage="evaluation-funnel"
    data_summary["diagnostics"]=funnel(config,output,rows,log)
    write(output,"dataset-summary.json",data_summary)
    receipt={"dataset_sha256":dataset_sha,
             "context_data_sha256":digest(Path(__file__).with_name("context_data.py")),
             "replay_sha256":digest(Path(__file__).with_name("replay.py")),
             "outcomes_sha256":digest(output/"native-outcomes.jsonl")}
    write(output,"noise-cache-receipt.json",receipt)
    if cfg.get("baseline_run") and cfg["calibration"].get("bound_to_baseline_dev"):
        previous=Path(cfg["baseline_run"])
        baseline_model,baseline_saved=load_checkpoint(previous/"model.pt")
        if not compatible(baseline_saved,cfg) or digest(previous/"dataset.jsonl")!=baseline_saved["dataset_sha256"]:
            raise ValueError("Baseline model or dataset changed")
        dev=[r for r in rows if r["split"]=="dev" and r.get("view")=="noisy" and r["shadow_eligible"] and r["novel"]]
        probabilities_dev=predict(baseline_model,dev,baseline_saved,cfg["groups"])
        metric=shadow_metrics(dev,probabilities_dev,cfg["groups"],thresholds(baseline_saved,cfg["groups"]))
        budgets={g["id"]:{c:0 for c in g["characters"]} for g in cfg["groups"]}
        for change in metric["changes"]:
            if change["event"]=="harm":
                budgets[cfg["groups"][change["group"]]["id"]][change["label"]]+=1
        cfg["calibration"]["baseline_dev_harm_budget"]=budgets
        write(output,"baseline-dev-risk.json",{"checkpoint_sha256":digest(previous/"model.pt"),
                                                "budget":budgets,"metrics":metric,"split":"dev"})
        write(output,"derived-calibration.json",cfg["calibration"])
        log.emit("FROZEN BASELINE DEV RISK "+json.dumps(budgets,ensure_ascii=False))
    models={}
    trainings={}
    # All candidates are declared before test/131 inspection.
    if cfg.get("prior_reference_run") and load_checkpoint(Path(cfg["prior_reference_run"])/"model.pt")[1]["groups"]==cfg["groups"]:
        log.stage="frozen-backbone-recalibration"
        folder=output/"recalibrated"
        folder.mkdir()
        reference=Path(cfg["prior_reference_run"])
        model,saved,training=recalibrate(rows,cfg,reference,folder,log,dataset_sha)
        models["recalibrated"]=(model,saved,folder/"model.pt")
        trainings["recalibrated"]=training
    else:
        write(output,"recalibration-omitted.json",{"reason":"No identical-family frozen backbone; old checkpoints remain comparison-only"})
    for variant in ("balanced","denoised"):
        log.stage="train-"+variant
        folder=output/variant
        folder.mkdir()
        local=deepcopy(cfg);local["_variant"]=variant
        model,saved,training=train(rows,local,folder,log,dataset_sha)
        models[variant]=(model,saved,folder/"model.pt")
        trainings[variant]=training
    selected=max(trainings,key=lambda name:development_rank(trainings[name]))
    selection={"selected":selected,"criterion":"maximum configured native dev utility subject to baseline dev harm budgets; ties by inference macro dev NLL",
               "ranks":{name:development_rank(value) for name,value in trainings.items()},
               "test_and_131_used_for_selection":False}
    write(output,"selection.json",selection)
    log.emit("FROZEN VARIANT "+json.dumps(selection))
    shutil.copyfile(models[selected][2],output/"model.pt")
    write(output,"training.json",trainings[selected])
    baseline=cfg.get("baseline_run")
    legacy_keys=set()
    if baseline:
        previous=Path(baseline)
        old_model,old_saved=load_checkpoint(previous/"model.pt")
        if not compatible(old_saved,cfg):
            raise ValueError("Baseline family/window does not match experiment")
        if digest(previous/"dataset.jsonl")!=old_saved["dataset_sha256"]:
            raise ValueError("Baseline dataset changed")
        reference_indices={old:new for new,old in mapping(old_saved,cfg["groups"]).items()}
        for line in (previous/"dataset.jsonl").open():
            row=json.loads(line)
            if row["split"]=="test" and row["group"] in reference_indices:
                legacy_keys.add(key({**row,"group":reference_indices[row["group"]]}))
        models={"previous":(old_model,old_saved,previous/"model.pt"),**models}
    if cfg.get("prior_reference_run"):
        previous=Path(cfg["prior_reference_run"])
        old_model,old_saved=load_checkpoint(previous/"model.pt")
        if not compatible(old_saved,cfg):
            raise ValueError("Prior reference family/window mismatch")
        if digest(previous/"dataset.jsonl")!=old_saved["dataset_sha256"]:
            raise ValueError("Prior reference dataset changed")
        models={"previous_fixed":(old_model,old_saved,previous/"model.pt"),**models}
    if cfg.get("audit_reference_run"):
        previous=Path(cfg["audit_reference_run"])
        old_model,old_saved=load_checkpoint(previous/"model.pt")
        if not compatible(old_saved,cfg) or digest(previous/"dataset.jsonl")!=old_saved["dataset_sha256"]:
            raise ValueError("Audit reference model or dataset changed")
        models={"previous_adaptive":(old_model,old_saved,previous/"model.pt"),**models}
    log.stage="original-reading-control"
    data_summary["reading_control"]=generate_controls(config,output,log,env.engine,noisy)
    write(output,"dataset-summary.json",data_summary)
    log.stage="frozen-holdout"
    reports={}
    for name,(model,saved,checkpoint) in models.items():
        reports[name]={"checkpoint":str(checkpoint),"checkpoint_sha256":digest(checkpoint),
                       "parameters":sum(p.numel() for p in model.parameters()),
                       "thresholds":saved["thresholds"],"holdout":holdout(model,saved,rows,legacy_keys,cfg["groups"])}
        log.emit("HOLDOUT "+name+" "+json.dumps(reports[name]["holdout"]["all"]["per_character"],ensure_ascii=False))
    log.stage="fixed-131-replay"
    snapshots=regression(config,output,log,args.engine or config.get("runtime",{}).get("engine"),
                         args.database or config.get("runtime",{}).get("candidate_database"))
    for name,(model,saved,checkpoint) in models.items():
        shadow={}
        for label,sample in snapshots.items():
            rs=sample["samples"]
            ps=predict(model,rs,saved,cfg["groups"])
            metric=shadow_metrics(rs,ps,cfg["groups"],thresholds(saved,cfg["groups"]))
            metric["false_change_rate_95pct_wilson_upper"]=wilson_upper(metric["harm"],metric["baseline_correct"])
            metric.update({k:v for k,v in sample.items() if k!="samples"})
            metric["per_article"]={}
            for article in sample["articles"]:
                pairs=[(r,p) for r,p in zip(rs,ps) if r["article"]==article["id"]]
                per=shadow_metrics([r for r,p in pairs],[p for r,p in pairs],cfg["groups"],thresholds(saved,cfg["groups"]))
                metric["per_article"][article["id"]]={k:v for k,v in per.items() if k not in ("changes","interpretation","by_group")}
            shadow[label]=metric
            log.emit("SHADOW "+name+"/"+label+" "+json.dumps({k:v for k,v in metric.items() if not isinstance(v,(dict,list))}))
        reports[name]["shadow"]=shadow
        write(output,"comparison-"+name+".json",reports[name])
    log.stage="performance"
    for name,(_,saved,checkpoint) in models.items():
        environment=os.environ.copy();environment["PYTHONPATH"]=str(cooker)
        target=output/("performance-"+name+".json")
        command=[sys.executable,"-B","-m","keykey_model.context_benchmark",str(checkpoint),str(dataset),str(target)]
        process=subprocess.run(command,env=environment,capture_output=True,text=True)
        (output/("performance-"+name+".log")).write_text(process.stdout+process.stderr)
        log.path("CREATE",target)
        if process.returncode:
            raise ValueError("Performance failed for "+name)
        reports[name]["performance"]=json.loads(target.read_text())
        write(output,"comparison-"+name+".json",reports[name])
    summary={"role":"isolated from-scratch ablation with optional experimental native core; no production adoption","selection":selection,
             "dataset_sha256":dataset_sha,"data":data_summary,"models":reports,
             "native_engine":env.native_engine_info,
             "shadow_inputs_sha256":digest(output/"shadow-frozen-inputs.json"),
             "limitations":["inferred labels, not manually annotated grammar gold","known regression, not new end-to-end blind data",
                            "independent shadow character decisions, not actual typing action deltas",
                            "Python/PyTorch memory is not native/mobile deployment memory"]}
    write(output,"experiment.json",summary)
    selected_report=reports[selected]
    # Stable ordinary eval-context layout for the chosen frozen candidate.
    review={"role":summary["role"],"checkpoint":str(output/"model.pt"),"checkpoint_sha256":digest(output/"model.pt"),
            "dataset":str(dataset),"dataset_sha256":dataset_sha,"data":data_summary,
            "training":{k:trainings[selected][k] for k in ("parameters","selected_epoch","checkpoint_bytes")},
            "holdout":selected_report["holdout"],"shadow":selected_report["shadow"],
            "performance":selected_report["performance"],"selection":selection,
            "native_engine":env.native_engine_info,"shadow_inputs_sha256":summary["shadow_inputs_sha256"]}
    review["training"]["thresholds"] = models[selected][1]["thresholds"]
    write(output,"review.json",review)
    write(output,"holdout.json",selected_report["holdout"])
    write(output,"shadow-results.json",selected_report["shadow"])
    write(output,"performance.json",selected_report["performance"])
    if cfg.get("native_context",{}).get("enabled"):
        from .context_native import run as native_run
        review["native_context"]=native_run(config,output,log,models[selected][0],models[selected][1],output/"model.pt",rows,snapshots)
        summary["native_context"]=review["native_context"]
        write(output,"review.json",review);write(output,"experiment.json",summary)
    log.finish("complete-isolated-review",{"selected":selected,"review":str(output/"review.json"),"experiment":str(output/"experiment.json")})
    return summary
