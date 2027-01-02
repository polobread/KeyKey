"""Bounded class/reliability balancing and dev-only robust model selection (MIT)."""
from collections import Counter, defaultdict
import json, math, random, time
import torch
from .context_network import ContextNet, encode, probabilities, vocabulary, infer_logits
from .context_metrics import calibrate, calibrate_snapshots, classify
from .logging import digest
from .context_calibration import fit as fit_probability, attach, evaluate_raw, validate_spec


def class_weights(rows, groups, config):
    counts = {}
    for i,group in enumerate(groups):
        mass = {c:0.0 for c in group["characters"]}
        for row in rows:
            if row["split"]=="train" and row.get("view","clean")=="clean" and row["group"]==i:
                mass[row["label"]] += row.get("sample_weight",1.0)
        if any(v<=0 for v in mass.values()):
            raise ValueError("Every context class needs reliable training mass")
        counts[group["id"]] = mass
    total = sum(sum(v.values()) for v in counts.values())
    weights = []
    for group in groups:
        mass = counts[group["id"]]
        base = max(mass.values())
        raw = [min(config["maximum_weight"],(base/mass[c])**config["power"]) for c in group["characters"]]
        normalization = sum(mass[c]*v for c,v in zip(group["characters"],raw))/sum(mass.values())
        group_scale = total/(len(groups)*sum(mass.values()))
        weights.append([v/normalization*group_scale for v in raw])
    return weights,counts


def macro_loss(losses, rows):
    strata = defaultdict(lambda:[0.0,0.0])
    for loss,row in zip(losses,rows):
        weight = row.get("sample_weight",1.0)
        key = row.get("view","clean"),row["group"],row["label"]
        strata[key][0] += loss*weight
        strata[key][1] += weight
    return sum(a/b for a,b in strata.values() if b)/sum(b>0 for a,b in strata.values())


def train(rows, cfg, output, log, dataset_sha):
    seed = cfg["seed"]
    random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(cfg["training"]["threads"])
    groups = cfg["groups"]
    variant = cfg.get("_variant","balanced")
    valid = lambda r:r["label"] in groups[r["group"]]["characters"]
    training = [r for r in rows if r["split"]=="train" and r.get("view","clean") in ("clean","noisy") and valid(r) and r.get("sample_weight",1)>0
                and (variant=="denoised" or r.get("view","clean")=="clean")]
    development = [r for r in rows if r["split"]=="dev" and r.get("view","clean") in ("clean","noisy") and valid(r) and r.get("sample_weight",1)>0]
    noisy_dev = [r for r in rows if r["split"]=="dev" and r.get("view")=="noisy" and r["shadow_eligible"]]
    probability_spec = cfg["probability_calibration"]
    validate_spec(probability_spec)
    vocab = vocabulary(training)
    x,g,y = encode(training,vocab,groups)
    dx,dg,dy = encode(development,vocab,groups)
    balance = cfg["training"].get("balance",{"power":0.75,"maximum_weight":16})
    weights,counts = class_weights(rows,groups,balance)
    row_weights = torch.tensor([weights[r["group"]][groups[r["group"]]["characters"].index(r["label"])]
                                *r.get("sample_weight",1.0) for r in training])
    # Every original target contributes at most one clean and one native view.
    if variant=="denoised":
        row_weights *= torch.tensor([cfg["noise"]["mixture"] if r.get("view")=="noisy" else 1-cfg["noise"]["mixture"]
                                     for r in training])
    model = ContextNet(len(vocab),groups,cfg["radius"],**cfg["network"])
    bias = [[math.log(v) for v in values] for values in weights]
    model.inference_bias = None
    model.temperatures = None
    count = sum(p.numel() for p in model.parameters())
    log.emit(f"RANDOM INIT variant={variant}; seed={seed}; parameters={count:,}; no pretrained weights")
    log.emit("BALANCE "+json.dumps({"mass":counts,"weights":weights},ensure_ascii=False))
    optimizer = torch.optim.AdamW(model.parameters(),lr=cfg["training"]["learning_rate"],weight_decay=0.01)
    generator = torch.Generator().manual_seed(seed)
    batch = cfg["training"]["batch_size"]
    history,best,patience = [],float("inf"),0
    started = time.monotonic()
    checkpoint = output/"model.pt"
    best_report = None
    for epoch in range(1,cfg["training"]["epochs"]+1):
        model.train()
        order = torch.randperm(len(x),generator=generator)
        loss_sum,weight_sum = 0.0,0.0
        for step,start in enumerate(range(0,len(x),batch),1):
            positions = order[start:start+batch]
            bx = x[positions].clone()
            truncate = torch.rand(len(bx),generator=generator)<0.35
            for side in (-1,1):
                lengths = torch.randint(0,cfg["radius"]+1,(len(bx),),generator=generator)
                for distance in range(1,cfg["radius"]+1):
                    bx[truncate & (lengths<distance),cfg["radius"]+side*distance] = 0
            optimizer.zero_grad(set_to_none=True)
            losses = torch.nn.functional.cross_entropy(model(bx,g[positions]),y[positions],reduction="none")
            loss = (losses*row_weights[positions]).sum()/row_weights[positions].sum()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.0)
            optimizer.step()
            loss_sum += (losses.detach()*row_weights[positions]).sum().item()
            weight_sum += row_weights[positions].sum().item()
            if step%100==0:
                log.progress(f"{variant} epoch {epoch}",min(start+batch,len(x)),len(x))
        raw_dev=evaluate_raw(model,dx,dg)
        probability_report=fit_probability(raw_dev,dg,dy,development,groups,bias,probability_spec)
        attach(model,probability_report)
        score=probability_report["macro_nll"]
        record={"epoch":epoch,"train_loss":loss_sum/weight_sum,"dev_macro_loss":score,
                "dev_raw_macro_loss":probability_report["raw_macro_nll"],
                "prior_scales":probability_report["prior_scales"],
                "temperatures":probability_report["temperatures"],
                "elapsed_seconds":time.monotonic()-started}
        history.append(record)
        log.emit("EPOCH "+json.dumps(record))
        if score<best:
            best,patience = score,0
            best_report = probability_report
            log.path("WRITE",checkpoint)
            torch.save({"format":1,"state_dict":model.state_dict(),"vocabulary":vocab,"groups":groups,
                        "radius":cfg["radius"],"network":cfg["network"],"seed":seed,"epoch":epoch,
                        "dataset_sha256":dataset_sha,"variant":variant,
                        "initialization":"random; no external pretrained weights","torch_version":str(torch.__version__),
                        "base_inference_bias":bias,"inference_bias":probability_report["inference_bias"],
                        "prior_scales":probability_report["prior_scales"],"temperatures":probability_report["temperatures"]},checkpoint)
        else:
            patience += 1
        if patience>=cfg["training"]["patience"]:
            break
    from .context_network import load_checkpoint
    model,saved = load_checkpoint(checkpoint)
    temperatures = saved["temperatures"]
    if noisy_dev:
        ps = probabilities(model,noisy_dev,vocab,groups)
        thresholds,calibration = calibrate_snapshots(noisy_dev,ps,groups,cfg["calibration"])
    else:
        ps = probabilities(model,development,vocab,groups)
        thresholds,calibration = calibrate(development,ps,groups,cfg["calibration"])
    saved.update(thresholds=thresholds)
    torch.save(saved,checkpoint)
    result = {"variant":variant,"parameters":count,"vocabulary":len(vocab),"selected_epoch":saved["epoch"],
              "selection":"minimum macro NLL across dev view/family/character strata",
              "selection_loss":best,"history":history,"class_mass":counts,"class_weights":weights,
              "temperatures":temperatures,"prior_scales":saved["prior_scales"],
              "probability_calibration":best_report,"calibration":calibration,
              "checkpoint_sha256":digest(checkpoint),"checkpoint_bytes":checkpoint.stat().st_size,
              "training_seconds":time.monotonic()-started,
              "dev":classify(development,probabilities(model,development,vocab,groups),groups)}
    assert_calibration_recall(model,saved,development,best_report)
    (output/"training.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    log.emit("FROZEN THRESHOLDS "+variant+" "+json.dumps(thresholds))
    return model,saved,result


def assert_calibration_recall(model,saved,rows,report):
    ps=probabilities(model,rows,saved["vocabulary"],saved["groups"])
    observed=Counter()
    totals=Counter()
    for row,p in zip(rows,ps):
        group=saved["groups"][row["group"]]
        name=row.get("view","clean")+":"+row["label"]
        key=group["id"],name
        totals[key]+=1
        observed[key]+=group["characters"][max(range(len(p)),key=p.__getitem__)]==row["label"]
    for group,value in report["groups"].items():
        for name,counts in value["selected"]["correct_by_view_character"].items():
            if observed[group,name]!=counts["calibrated"] or totals[group,name]!=counts["total"]:
                raise ValueError("Reloaded calibration differs from selected development result")
            if observed[group,name]<counts["raw"]:
                raise ValueError("Calibration reduced a protected character recall")


def recalibrate(rows,cfg,source,output,log,dataset_sha):
    from .context_network import load_checkpoint
    started=time.monotonic()
    model,saved=load_checkpoint(source/"model.pt")
    if saved["groups"]!=cfg["groups"] or saved["radius"]!=cfg["radius"]:
        raise ValueError("Recalibration family/window mismatch")
    if digest(source/"dataset.jsonl")!=saved["dataset_sha256"]:
        raise ValueError("Recalibration source data changed")
    original_state={k:v.clone() for k,v in model.state_dict().items()}
    groups=cfg["groups"]
    valid=lambda r:r["label"] in groups[r["group"]]["characters"]
    development=[r for r in rows if r["split"]=="dev" and r.get("view","clean") in ("clean","noisy") and valid(r) and r.get("sample_weight",1)>0]
    native_dev=[r for r in rows if r["split"]=="dev" and r.get("view")=="noisy" and r["shadow_eligible"]]
    if not native_dev:raise ValueError("Frozen-backbone calibration needs native development views")
    x,g,y=encode(development,saved["vocabulary"],groups)
    base_bias=saved.get("base_inference_bias",saved.get("inference_bias"))
    if base_bias is None:base_bias=[[0.0]*len(g["characters"]) for g in groups]
    result=fit_probability(evaluate_raw(model,x,g),g,y,development,groups,base_bias,cfg["probability_calibration"])
    attach(model,result)
    ps=probabilities(model,native_dev,saved["vocabulary"],groups)
    thresholds,calibration=calibrate_snapshots(native_dev,ps,groups,cfg["calibration"])
    saved.update(base_checkpoint_sha256=digest(source/"model.pt"),
                 base_training_dataset_sha256=saved.get("base_training_dataset_sha256",saved["dataset_sha256"]),
                 calibration_dataset_sha256=dataset_sha,dataset_sha256=dataset_sha,
                 variant="recalibrated",base_inference_bias=base_bias,
                 inference_bias=result["inference_bias"],prior_scales=result["prior_scales"],
                 temperatures=result["temperatures"],thresholds=thresholds)
    if not all(torch.equal(original_state[k],v) for k,v in model.state_dict().items()):
        raise ValueError("Recalibration changed backbone tensors")
    assert_calibration_recall(model,saved,development,result)
    checkpoint=output/"model.pt"
    log.path("WRITE",checkpoint);torch.save(saved,checkpoint)
    report={"variant":"recalibrated","parameters":sum(p.numel() for p in model.parameters()),
            "selected_epoch":saved["epoch"],"selection_loss":result["macro_nll"],
            "probability_calibration":result,"calibration":calibration,
            "prior_scales":result["prior_scales"],"temperatures":result["temperatures"],
            "checkpoint_bytes":checkpoint.stat().st_size,"checkpoint_sha256":digest(checkpoint),
            "base_checkpoint_sha256":saved["base_checkpoint_sha256"],"backbone_tensors_identical":True,
            "training_seconds":time.monotonic()-started,
            "dev":classify(development,probabilities(model,development,saved["vocabulary"],groups),groups)}
    (output/"training.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    log.emit("FROZEN RECALIBRATION "+json.dumps({"prior_scales":result["prior_scales"],"temperatures":result["temperatures"],"thresholds":thresholds}))
    return model,saved,report
