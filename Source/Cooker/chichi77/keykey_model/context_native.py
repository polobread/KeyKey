"""Export, native parity, measured closed-loop replay and native performance (MIT)."""
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import Counter
import json,subprocess,time,statistics
from .logging import digest
from . import replay
from .context_export import export
from .context_data import signature
from .context_metrics import decision
from .scoring import exclude_position_actions


def write(root,name,value):
    (root/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n")


class NativeEngine(replay.Engine):
    def __init__(self,database,binary,model,document,barriers,events):
        command=[str(binary),str(database)]
        if model:command += ["--context-model",str(model)]
        self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8",bufsize=1)
        self.blocks=[i for i,b in enumerate(document) if b["han"]]
        self.number=-1;self.barriers=barriers;self.events=events
        identity=self.call("model")
        if model and identity.get("format") not in ("chichi77-context-v1","chichi77-context-v2"):raise ValueError("Native model handshake failed")
    def call(self,command,argument=""):
        value=super().call(command,argument)
        if command=="reset":
            self.number+=1
            super().call("guard",json.dumps([p for b,p in self.barriers if b==self.blocks[self.number]]))
        if command=="context":
            for event in value["events"]:self.events.append({**event,"block":self.blocks[self.number]})
        return value


def before_correct(engine,limit,state,boundary):
    value=engine.call("context",boundary)
    if boundary=="shift":limit=value["segments"][0]["length"]
    elif boundary=="commit":limit=len(value["text"])
    return value,limit


def parity(binary,model_file,model,saved,rows,log,source_groups=None):
    from .context_network import probabilities
    # Stratified deterministic clean/noisy dev/test coverage, including OOV/boundaries.
    from .context_support import mapping
    indices=mapping(saved,source_groups or saved["groups"])
    cohorts={}
    for r in rows:
        if r["group"] not in indices:continue
        r={**r,"group":indices[r["group"]]}
        key=(r["group"],r["split"],r.get("view","clean"),r.get("input_view","source"))
        bucket=cohorts.setdefault(key,[])
        if len(bucket)<80:bucket.append(r)
    sample=[r for bucket in cohorts.values() for r in bucket]
    ps=probabilities(model,sample,saved["vocabulary"],saved["groups"])
    requests=[{"group":saved["groups"][r["group"]]["id"],"context":r["context"]} for r in sample]
    import psutil,threading
    process=subprocess.Popen([str(binary),"--infer",str(model_file)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8")
    peak=[0];stop=threading.Event()
    def monitor():
        p=psutil.Process(process.pid)
        while not stop.wait(.002):
            try:peak[0]=max(peak[0],p.memory_info().rss)
            except psutil.Error:break
    thread=threading.Thread(target=monitor);thread.start()
    # Popen.communicate drains stdout concurrently, including large batches.
    stdout,stderr=process.communicate(json.dumps(requests,ensure_ascii=False)+"\n",timeout=300)
    stop.set();thread.join()
    if process.returncode:raise ValueError("Native parity failed: "+stderr)
    got=json.loads(stdout)
    if isinstance(got,dict) or len(got)!=len(sample):raise ValueError("Invalid native inference response: "+str(got)[:300])
    differences=[];mismatches=[]
    for i,(r,p,v) in enumerate(zip(sample,ps,got)):
        differences.extend(abs(a-b) for a,b in zip(p,v["probabilities"]))
        group=saved["groups"][r["group"]]
        expected=decision(p,group,saved["thresholds"][group["id"]])
        if expected!=v["proposal"]:mismatches.append({"index":i,"python":expected,"rust":v["proposal"]})
    maximum=max(differences,default=0)
    if maximum>1e-4 or mismatches:raise ValueError(f"Python/Rust inference parity failed max={maximum} decisions={len(mismatches)}")
    ns=sorted(v["latency_ns"] for v in got)
    q=lambda fraction:ns[min(len(ns)-1,int((len(ns)-1)*fraction))]/1e6
    result={"samples":len(sample),"max_absolute_probability_error":maximum,"proposal_mismatches":mismatches,
            "numerical_tolerance":1e-4,"native_latency_ms":{"p50":q(.5),"p95":q(.95),"p99":q(.99)},
            "native_process_peak_rss_bytes":peak[0],"threads":1,
            "note":"native inference time excludes IPC and load; process peak includes JSON parsing and batched response; no PyTorch in native worker"}
    log.emit("NATIVE PARITY "+json.dumps(result));return result


def replay_one(binary,model_file,db,article,policy):
    events=[];document=article["blocks"];barriers={tuple(v) for v in article.get("name_barriers",[])}
    factory=lambda database:NativeEngine(database,binary,model_file,document,barriers,events)
    report=replay.evaluate(document,db,policy,engine_factory=factory,before_correct=before_correct)
    filtered=exclude_position_actions(report,document,{tuple(v) for v in article.get("excluded",[])},"person_name_and_character")
    eligible=[]
    excluded={tuple(v) for v in article.get("excluded",[])}
    for event in events:
        if (event["block"],event["position"]) in excluded:continue
        truth=document[event["block"]]["text"][event["position"]]
        event={**event,"label":truth,"event":"unchanged"}
        if event["applied"]:
            event["event"]="repair" if event["prediction"]==truth else ("harm" if event["before"]==truth else "wrong_change")
        eligible.append(event)
    return {"id":article["id"],"total_actions":filtered["total_actions"],"correction_actions":filtered["correction_actions"],
            "full_actions":report["total_actions"],"character_corrections":filtered["character_correction_summary"],"events":eligible}


def runtime_risk(reports,groups,rows,calibration):
    indices={g["id"]:i for i,g in enumerate(groups)}
    train={signature(r) for r in rows if r["split"]=="train"}
    grouped={g["id"]:{c:Counter() for c in g["characters"]} for g in groups}
    total=Counter()
    for report in reports:
        for event in report["events"]:
            g=indices[event["group"]]
            if signature({"group":g,"context":event["context"]}) in train:continue
            label=event["label"]
            total[event["group"]]+=1
            if label not in grouped[event["group"]]:continue
            c=grouped[event["group"]][label]
            c["support"]+=1
            c["baseline_correct"]+=event["before"]==label
            c[event["event"]]+=1
    result={};passed=True
    budgets=calibration.get("baseline_dev_harm_budget",{})
    for group in groups:
        name=group["id"];chars=grouped[name]
        changes=sum(c["repair"]+c["harm"]+c["wrong_change"] for c in chars.values())
        evidence=total[name]>=calibration["minimum_dev_examples"] and all(c["baseline_correct"]>=calibration["minimum_dev_per_character"] for c in chars.values())
        harm_ok=all(c["harm"]<=budgets.get(name,{}).get(ch,0) and
                    c["harm"]<=calibration["maximum_conditional_false_change_rate"]*c["baseline_correct"] for ch,c in chars.items())
        safe=(changes==0 or (evidence and harm_ok))
        result[name]={"novel_dev_events":total[name],"characters":{ch:dict(c) for ch,c in chars.items()},
                      "support_sufficient":evidence,"changes":changes,"passed":safe,"inactive_noop":changes==0}
        passed &= safe
    return {"passed":bool(passed),"groups":result,"policy":"diagnostic frozen dev gate; no retuning on closed-loop holdout; lack of support is allowed only for a group with zero changes"}


def run(config,output,log,model,saved,checkpoint,rows,snapshots):
    from .native_engine import prepare
    from .context_network import load_checkpoint
    cfg=config["context_model"];spec=cfg["native_context"];root=output/"native-context";root.mkdir()
    log.stage="native-context-build"
    repo=Path(__file__).resolve().parents[4]
    env=SimpleNamespace(config={**config,"native_engine":spec},output=root,log=log,repo=repo,engine=None,
                        path=lambda p:Path(p),write_json=lambda n,v:write(root,n,v))
    prepare(env);binary=env.engine
    models={"selected":(model,saved,Path(checkpoint))}
    reference=cfg.get("audit_reference_run") or cfg.get("baseline_run")
    if reference:
        old,meta=load_checkpoint(Path(reference)/"model.pt");models["previous"]=(old,meta,Path(reference)/"model.pt")
    manifests={};parities={}
    for name,(m,meta,path) in models.items():
        target=root/(name+".json");manifests[name]=export(path,meta,target,config["validation"]["policy"])
        log.path("READ",path);log.path("CREATE",target);log.path("CREATE",target.with_suffix(".manifest.json"))
        parities[name]=parity(binary,target,m,meta,rows,log,cfg["groups"])
    write(root,"parity.json",parities)
    frozen=json.loads((output/"shadow-frozen-inputs.json").read_text())
    documents_path=output/"noise-documents.jsonl"
    if not documents_path.exists() and cfg.get("input_run"):documents_path=Path(cfg["input_run"])/"noise-documents.jsonl"
    documents=[json.loads(line) for line in documents_path.open()]
    log.path("READ",documents_path)
    groups=cfg["groups"];policy=replay.Policy(**config["validation"]["policy"])
    reference_db=Path(config["reference_database"])
    sets={"fixed131-"+label:(Path(info["database"]),frozen) for label,info in snapshots.items()}
    for split in ("dev","test"):
        views=sorted({d.get("input_view","source") for d in documents if d["split"]==split})
        for view in views:
            articles=[]
            for doc in documents:
                if doc["split"]!=split or doc.get("input_view","source")!=view:continue
                blocks=[{"han":True,"text":r["text"],"queries":r["queries"]} for r in doc["runs"]]
                articles.append({"id":doc["article"],"blocks":blocks,"excluded":[],"name_barriers":[]})
            label=("heldout" if view=="source" else view)+"-"+split
            sets[label]=(reference_db,articles)
    jobs=[];reports={};workers=spec.get("workers",8)
    before={str(db):digest(db) for db,articles in sets.values()}
    log.stage="native-closed-loop"
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for label,(db,articles) in sets.items():
            for name in ("baseline","previous","selected") if "previous" in models else ("baseline","selected"):
                reports[(label,name)]=[]
                path=None if name=="baseline" else root/(name+".json")
                for article in articles:jobs.append((pool.submit(replay_one,binary,path,db,article,policy),label,name))
        index={future:(label,name) for future,label,name in jobs}
        for n,future in enumerate(as_completed(index),1):
            label,name=index[future];value=future.result();reports[(label,name)].append(value)
            with (root/"completed-replays.jsonl").open("a") as ledger:
                ledger.write(json.dumps({"set":label,"model":name,"result":value},ensure_ascii=False)+"\n")
            if n%25==0 or n==len(jobs):log.progress("native closed loop",n,len(jobs))
    summary={};all_details={}
    for label,(db,articles) in sets.items():
        by={name:sorted(value,key=lambda r:r["id"]) for (source,name),value in reports.items() if source==label}
        base={r["id"]:r for r in by["baseline"]};result={}
        if label.startswith("fixed131-"):
            expected={r["id"]:r for r in snapshots[label.removeprefix("fixed131-")]["articles"]}
            for name,r in base.items():
                if any(r[k]!=expected[name][k] for k in ("total_actions","correction_actions")):
                    raise ValueError("Default native evaluator changed frozen baseline: "+label+"/"+name)
        for name,items in by.items():
            deltas=[r["total_actions"]-base[r["id"]]["total_actions"] for r in items]
            event_counts=Counter(e["event"] for r in items for e in r["events"])
            result[name]={"articles":len(items),"total_actions":sum(r["total_actions"] for r in items),
                          "correction_actions":sum(r["correction_actions"] for r in items),"delta_actions":sum(deltas),
                          "improved":sum(d<0 for d in deltas),"equal":sum(d==0 for d in deltas),"regressed":sum(d>0 for d in deltas),
                          "events":dict(event_counts),"per_article":[{"id":r["id"],"actions":r["total_actions"],"delta":d} for r,d in zip(items,deltas)]}
            if label.endswith("-dev") and name!="baseline":
                # Old models may not cover new groups; unsupported groups are no-op.
                result[name]["runtime_risk"]=runtime_risk(items,groups,rows,cfg["calibration"])
        summary[label]=result;all_details[label]=by
        log.emit("CLOSED LOOP "+label+" "+json.dumps({n:{k:v for k,v in r.items() if k not in ("per_article","runtime_risk")} for n,r in result.items()}))
    for path,sha in before.items():
        if digest(Path(path))!=sha:raise ValueError("Read-only DB changed: "+path)
    for manifest in manifests.values():
        if digest(Path(manifest["file"]))!=manifest["sha256"]:raise ValueError("Native export changed during evaluation")
    result={"scope":"feature-gated native core prototype; production frontends unchanged","engine":env.native_engine_info,
            "models":manifests,"parity":parities,"closed_loop":summary,
            "limitations":["fixed131 is known regression; heldout documents are model holdout, not unseen to DB",
                           "heldout dev/test action counts cover Han runs only, excluding punctuation/literal costs",
                           "inferred labels are not manually adjudicated grammar gold","local macOS CPU only; no mobile deployment claim",
                           "runtime risk diagnostic cannot authorize production adoption"]}
    write(root,"closed-loop-details.json",all_details);write(root,"review.json",result)
    log.path("CREATE",root/"closed-loop-details.json");log.path("CREATE",root/"review.json")
    return result
