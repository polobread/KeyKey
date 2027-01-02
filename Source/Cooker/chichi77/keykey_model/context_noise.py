"""Native normalized-reading snapshots and isolated dictionary-reading controls (MIT)."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import ast, hashlib, json, os, shutil, subprocess, sys, time
from .context_data import window, signature
from .readings import query_for_reading,reading
from .replay import Engine
from .context_diagnostics import read_jsonl

def snapshots(article,engine,database,groups,radius,policy,reading_view="normalized_group",outcomes=None):
    if reading_view not in ("normalized_group","dictionary_control"):
        raise ValueError("Unknown native reading view")
    control=reading_view=="dictionary_control"
    os.environ["GUANYINMA_TYPING_ENGINE"]=str(engine)
    query_groups={query_for_reading(g["reading"]):i for i,g in enumerate(groups)}
    rows=[]
    with Engine(Path(database)) as native:
        for run in article["runs"]:
            queries=run.get("source_queries",run["queries"]) if control else run["queries"]
            input_view=article.get("input_view","source")
            positions=sorted(map(int,run["targets"])) if input_view!="source" else [i for i,q in enumerate(queries) if q in query_groups]
            if control:positions=sorted(set(positions)|{int(p) for p in run["targets"]})
            if not positions:continue
            stop=min(len(queries),positions[-1]+policy["settle"])
            native.call("reset")
            offset=entered=0
            seen,protected=set(),set()
            deferred=set(run["deferred"])
            status={int(p):{"article":article["article"],"split":article["split"],"run":run["run"],
                           "position":int(p),"group":run["targets"][p]["group"],"input_view":input_view,"status":"not_reached_at_observation","reading_view":reading_view}
                    for p in run["targets"]}
            for entered,query in enumerate(queries[:stop],1):
                state=native.call("insert",query)
                if len(state["text"])!=entered-offset:raise ValueError("Native augmentation length differs from source")
                limit=max(0,entered-offset-policy["settle"]+1)
                if entered==len(queries):limit=len(state["text"])
                if entered-offset>policy["buffer"]:limit=max(limit,state["segments"][0]["length"])
                for local in range(min(limit,len(state["text"]))):
                    absolute=offset+local
                    if absolute in seen:continue
                    seen.add(absolute)
                    if absolute in protected or absolute in deferred:
                        if absolute in status:status[absolute].update(status="fixed_after_shift" if absolute in protected else "label_deferred",entered=entered,offset=offset)
                        continue
                    source_query=queries[absolute]
                    annotation=run["targets"].get(str(absolute))
                    if input_view!="source" and annotation is None:continue
                    if control:
                        if annotation is None:continue
                        group=annotation["group"]
                    else:
                        if source_query not in query_groups:continue
                        group=query_groups[source_query]
                    target=run["text"][absolute];baseline=state["text"][local]
                    if target in groups[group]["characters"] and annotation is None:continue
                    left,right=max(0,local-radius),min(len(state["text"]),local+radius+1)
                    visible=state["text"][left:right]
                    gold=run["text"][offset+left:offset+right]
                    context_errors=sum(a!=b for k,(a,b) in enumerate(zip(visible,gold)) if k!=local-left)
                    row={"article":article["article"],"source":article["source"],"split":article["split"],
                         "run":run["run"],"position":absolute,"group":group,"label":target,
                         "baseline":baseline,"view":"reading_control" if control else "noisy",
                         "context":window(visible,local-left,radius),
                         "reading_evidence":annotation["reading_evidence"] if annotation else "outside_family",
                         "sample_weight":0.0 if control else annotation["sample_weight"] if annotation else 0.0,
                         "input_view":input_view,
                         "shadow_eligible":not control and baseline in groups[group]["characters"],
                         "context_errors":context_errors,"entered":entered,"offset":offset,
                         "visible_preview":visible,"reading_view":reading_view}
                    if annotation and "reading" in annotation:
                        row["reading"]={**annotation["reading"],"actual_query":source_query,
                                        "actual_reading":reading(source_query),"view":reading_view,
                                        "origin":"dictionary_inferred_control" if control else annotation["reading"]["origin"]}
                    rows.append(row)
                    if absolute in status:status[absolute].update(status="captured",entered=entered,offset=offset,baseline=baseline)
                if entered-offset>policy["buffer"]:
                    state=native.call("shift");offset+=len(state["popped"])
                    if state["segments"]:protected.update(range(offset,offset+state["segments"][0]["length"]))
            if outcomes is not None:outcomes.extend(status.values())
    return rows

def worker(job_path,output_path):
    job=json.loads(Path(job_path).read_text());done=examples=0
    with Path(output_path).open("x") as stream,Path(job.get("outcome_path",str(output_path)+".outcomes")).open("x") as ledger:
        for article in job["articles"]:
            statuses=[]
            rows=snapshots(article,job["engine"],job["database"],job["groups"],job["radius"],job["policy"],job.get("reading_view","normalized_group"),statuses)
            for row in rows:stream.write(json.dumps(row,ensure_ascii=False)+"\n")
            for row in statuses:ledger.write(json.dumps(row,ensure_ascii=False)+"\n")
            done+=1;examples+=len(rows)
            if done%10==0 or done==len(job["articles"]):
                stream.flush();ledger.flush()
                print(json.dumps({"worker":job["worker"],"done":done,"total":len(job["articles"]),"examples":examples}),flush=True)

def execute_jobs(documents,identity,folder,workers,log,view):
    jobs=[]
    for worker_id in range(workers):
        job=folder/f"job-{worker_id}.json";shard=folder/f"samples-{worker_id}.jsonl";ledger=folder/f"outcomes-{worker_id}.jsonl"
        job.write_text(json.dumps({**identity,"worker":worker_id,"articles":documents[worker_id::workers],
                                  "reading_view":view,"outcome_path":str(ledger)},ensure_ascii=False))
        jobs.append((job,shard,ledger))
    def one(spec):
        job,shard,ledger=spec
        environment=os.environ.copy();environment["PYTHONPATH"]=str(Path(__file__).resolve().parents[1])
        command=[sys.executable,"-B","-m","keykey_model.context_noise",str(job),str(shard)]
        child=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env=environment)
        transcript=[]
        for line in child.stdout:
            transcript.append(line);log.emit(("CONTROL " if view=="dictionary_control" else "NOISE ")+line.rstrip())
        child.stdout.close();code=child.wait()
        (job.with_suffix(".log")).write_text("".join(transcript))
        log.path("CREATE",shard);log.path("CREATE",ledger)
        if code:raise ValueError("Native worker failed; see "+str(job.with_suffix(".log")))
        return shard,ledger
    shards=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in as_completed([pool.submit(one,j) for j in jobs]):shards.append(future.result())
    rows=[json.loads(line) for shard,_ in sorted(shards) for line in shard.read_text().splitlines()]
    outcomes=[json.loads(line) for _,ledger in sorted(shards) for line in ledger.read_text().splitlines()]
    rows.sort(key=lambda r:(r["article"],r["run"],r["position"],r["group"]))
    return rows,outcomes

def generate(config,output,log,engine):
    cfg=config["context_model"];folder=output/"noise";folder.mkdir()
    documents=read_jsonl(output/"noise-documents.jsonl")
    workers=min(cfg["noise"]["workers"],len(documents))
    if not 1<=workers<=16:raise ValueError("noise.workers must be 1..16")
    from .logging import digest
    identity={"documents_sha256":digest(output/"noise-documents.jsonl"),"engine":str(engine),
              "engine_sha256":digest(engine),"database":config["reference_database"],
              "database_sha256":digest(config["reference_database"]),"policy":config["validation"]["policy"],
              "groups":cfg["groups"],"radius":cfg["radius"],"snapshot_schema":3,
              "label_rules_sha256":digest(cfg["label_rules"]),"generator_sha256":digest(Path(__file__))}
    if cfg.get("noise_cache"):return cached(config,output,log,identity)
    shutil.copyfile(Path(__file__),output/"noise-generator.py")
    started=time.monotonic()
    rows,outcomes=execute_jobs(documents,identity,folder,workers,log,"normalized_group")
    (output/"native-outcomes.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in outcomes))
    summary={"identity":identity,"workers":workers,"articles":len(documents),"seconds":time.monotonic()-started,
             "examples":dict(Counter(r["split"] for r in rows)),
             "noisy_neighbors":dict(Counter(r["split"] for r in rows if r["context_errors"])),
             "original_wrong":dict(Counter(r["split"] for r in rows if r["baseline"]!=r["label"])),
             "outcomes":dict(Counter(r["status"] for r in outcomes)),
             "rule":"fresh engine per article and typed-input condition; no oracle corrections; source and simulated input readings recorded separately"}
    (output/"noise-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    return rows,summary

def generate_controls(config,output,log,engine,normal):
    if not config["context_model"].get("diagnostics",{}).get("original_reading_control",False):return None
    from .context_diagnostics import reading_control_summary
    from .logging import digest
    documents=[r for r in read_jsonl(output/"noise-documents.jsonl") if r["split"] in ("dev","test") and r.get("input_view","source")=="source"]
    if not documents:return None
    folder=output/"reading-controls";folder.mkdir()
    cfg=config["context_model"];workers=min(cfg["noise"]["workers"],len(documents))
    identity={"engine":str(engine),"engine_sha256":digest(engine),"database":config["reference_database"],
              "database_sha256":digest(config["reference_database"]),"policy":config["validation"]["policy"],
              "groups":cfg["groups"],"radius":cfg["radius"],"safety_support":0}
    started=time.monotonic()
    rows,outcomes=execute_jobs(documents,identity,folder,workers,log,"dictionary_control")
    (output/"reading-control.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    (output/"reading-control-outcomes.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in outcomes))
    result=reading_control_summary(output,normal,rows,{**identity,"seconds":time.monotonic()-started,"articles":len(documents)})
    log.emit("READING CONTROL "+json.dumps(result,ensure_ascii=False))
    return result

def combine(clean,noisy,output):
    if any(r.get("view","clean")!="clean" for r in clean) or any(r.get("view")!="noisy" for r in noisy):
        raise ValueError("Reading controls must remain outside training and safety datasets")
    rows=clean+noisy
    signatures={s:{signature(r) for r in rows if r["split"]==s} for s in ("train","dev","test")}
    for row in rows:
        row["novel"]=(row["split"]!="train" and signature(row) not in signatures["train"]
                      and (row["split"]!="test" or signature(row) not in signatures["dev"]))
    (output/"dataset.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    return rows

def snapshot_ast(path):
    tree=ast.parse(Path(path).read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="snapshots")
    return ast.dump(function,include_attributes=False)

def cached(config,output,log,identity):
    from .logging import digest
    root=Path(config["context_model"]["noise_cache"]).resolve();started=time.monotonic()
    saved=json.loads((root/"noise-summary.json").read_text());receipt=json.loads((root/"noise-cache-receipt.json").read_text())
    for k in ("documents_sha256","engine_sha256","database_sha256","policy","groups","radius","label_rules_sha256"):
        if saved["identity"][k]!=identity[k]:raise ValueError("Noise cache input changed: "+k)
    if identity.get("snapshot_schema",1)>=2:
        if saved["identity"].get("snapshot_schema")!=identity["snapshot_schema"]:raise ValueError("Noise cache lacks provenance/outcomes")
        source_outcomes=root/"native-outcomes.jsonl"
        if not source_outcomes.exists() or digest(source_outcomes)!=receipt.get("outcomes_sha256"):
            raise ValueError("Noise cache outcome ledger changed")
        shutil.copyfile(source_outcomes,output/"native-outcomes.jsonl")
    source=root/"noise-generator.py"
    if digest(source)!=saved["identity"]["generator_sha256"] or snapshot_ast(source)!=snapshot_ast(Path(__file__)):
        raise ValueError("Noise cache generator changed")
    for k,name in (("context_data_sha256","context_data.py"),("replay_sha256","replay.py")):
        if digest(Path(__file__).with_name(name))!=receipt[k]:raise ValueError("Noise cache helper changed: "+name)
    if digest(root/"dataset.jsonl")!=receipt["dataset_sha256"]:raise ValueError("Noise cache dataset changed")
    rows=[r for r in read_jsonl(root/"dataset.jsonl") if r.get("view")=="noisy"]
    if dict(Counter(r["split"] for r in rows))!=saved["examples"]:raise ValueError("Noise cache row counts changed")
    shutil.copyfile(source,output/"noise-generator.py")
    summary={**saved,"source_generation_seconds":saved.get("source_generation_seconds",saved["seconds"]),
             "seconds":time.monotonic()-started,"reused_from":str(root),"dataset_sha256":receipt["dataset_sha256"]}
    (output/"noise-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    log.emit("VERIFIED NOISE CACHE "+str(root)+"; views="+str(len(rows)))
    return rows,summary

if __name__=="__main__":worker(*sys.argv[1:])
