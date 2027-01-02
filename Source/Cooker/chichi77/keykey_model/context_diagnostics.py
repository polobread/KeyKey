"""Reading provenance, complete evaluation funnels and risk diagnostics (MIT).
Metadata never enters the model, novelty signature, gradient data or safety counts.
"""
from collections import Counter,defaultdict
from pathlib import Path
import json
from .readings import reading
from .logging import digest

def source_key(row):
    return row["article"],row["run"],row["position"]

def key(row):
    return (*source_key(row),row.get("group",0),row.get("input_view","source"))

def write(output,name,value):
    (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n")

def read_jsonl(path):
    with Path(path).open() as stream:return [json.loads(line) for line in stream]

def reading_record(original,actual,group,evidence):
    return {"original_query":original,"actual_query":actual,
            "original_reading":reading(original) if original else None,
            "actual_reading":reading(actual) if actual else None,
            "group_reading":group["reading"],"changed":bool(evidence and original!=actual),
            "normalization_applied":bool(evidence),"normalization_changed":bool(evidence and original!=actual),
            "normalized_query":actual if evidence else None,
            "normalized_reading":reading(actual) if actual and evidence else None,
            "origin":("unreadable" if original is None else "evidence_supported_group_reading" if evidence else "dictionary_inferred_only"),
            "evidence":evidence,"human_keystroke_annotation":False}

def source_record(policy,words,position):
    j,word,inside,_=policy.source_span(words,position)
    left=word[:inside] or (words[j-1] if j else "")
    right=word[inside+1:] or (words[j+1] if j+1<len(words) else "")
    phrases=["".join(words[j-size:j]) for size in range(1,min(j,3)+1)] if inside==0 else [left]
    return {"source_token":word,"inside_source_token":inside,
            "source_left":left,"source_right":right,
            "left_modifier_evidence":[p for p in phrases if policy.modifier(p)],
            "right_predicate_evidence":bool(right in policy.verbs or policy.modifier(right))}

def review_reference(config,decisions,output,log):
    cfg=config["context_model"];reference=cfg.get("audit_reference_run")
    if not reference:return None
    path=Path(reference)/"label-decisions.jsonl"
    reasons=set(cfg.get("diagnostics",{}).get("review_reasons",[]))
    previous=read_jsonl(path)
    previous=[r for r in previous if r["split"]=="train" and r.get("deferred") in reasons]
    current={source_key(r):r for r in decisions if r["split"]=="train" and r.get("input_view","source")=="source"}
    reviewed=[]
    for old in previous:
        now=current.get(source_key(old))
        if now is None or now["character"]!=old["character"]:
            raise ValueError("Training review reference no longer aligns with source position")
        reviewed.append({"article":now["article"],"run":now["run"],"position":now["position"],
                         "character":now["character"],"previous_reason":old["deferred"],
                         "result":"accepted" if now["evidence"] else "deferred",
                         "evidence":now["evidence"],"deferred":now["deferred"],
                         "source_token":now.get("source_token"),"context":now.get("source_context"),
                         "left_modifier_evidence":now.get("left_modifier_evidence",[]),
                         "right_predicate_evidence":now.get("right_predicate_evidence"),
                         "reading":now.get("reading")})
    target=output/"training-candidate-review.jsonl"
    target.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in reviewed))
    summary={"role":"complete fixed training-only reference cohort; no per-position rule exceptions",
             "reference":str(path),"reference_sha256":digest(path),"candidates":len(reviewed),
             "results":dict(Counter(r["result"] for r in reviewed)),
             "decisions":dict(Counter(r["evidence"] or r["deferred"] for r in reviewed)),
             "reference_cohort_used_as_whitelist":False}
    write(output,"training-candidate-review.json",summary)
    log.emit("TRAINING COHORT REVIEW "+json.dumps(summary,ensure_ascii=False))
    return summary

def _signature(row):
    # Same exact signature as context_data; lazy import avoids import cycles.
    from .context_data import signature
    return signature(row)

def funnel(config,output,rows,log):
    if not config["context_model"].get("diagnostics",{}).get("enabled",True):return None
    if any(r.get("view","clean") not in ("clean","noisy") for r in rows):
        raise ValueError("Reading controls cannot enter the evaluation funnel support")
    decision_path=output/"label-decisions.jsonl"
    if not decision_path.exists():return None
    decisions=read_jsonl(decision_path)
    clean={key(r):r for r in rows if r["view"]=="clean"}
    noisy={key(r):r for r in rows if r["view"]=="noisy"}
    outcomes_path=output/"native-outcomes.jsonl"
    outcomes={key(r):r for r in read_jsonl(outcomes_path)} if outcomes_path.exists() else {}
    signatures=defaultdict(dict)
    for r in rows:
        if r["split"]=="train":signatures[_signature(r)][key(r)]=r
    counters=defaultdict(Counter);articles=defaultdict(lambda:defaultdict(set))
    group_counters=defaultdict(Counter)
    records=[]
    for d in decisions:
        k=key(d);c=clean.get(k);n=noisy.get(k);accepted=bool(d["evidence"])
        stage=counters[d["split"],d["character"]]
        flags={"source_targets":True,"accepted_labels":accepted,"clean_captured":c is not None,
               "native_captured":n is not None,
               "native_eligible":bool(n and n["shadow_eligible"]),
               "native_correct_all":bool(n and n["shadow_eligible"] and n["baseline"]==d["character"]),
               "native_novel":bool(n and n["shadow_eligible"] and n["novel"]),
               "native_correct_novel":bool(n and n["shadow_eligible"] and n["novel"] and n["baseline"]==d["character"])}
        for name,present in flags.items():
            group_counters[d["split"],config["context_model"]["groups"][d["group"]]["id"],d["character"],d.get("input_view","source")][name]+=int(present)
            stage[name]+=int(present)
            bucket=articles[d["split"],d["character"]][name]
            if present:bucket.add(d["article"])
        matches=signatures.get(_signature(n),{}) if n and d["split"]!="train" else {}
        records.append({**d,"stages":flags,"native_status":outcomes.get(k,{}).get("status","label_deferred" if not accepted else "missing_outcome"),
                        "native_baseline":n["baseline"] if n else None,
                        "native_novel":n["novel"] if n else None,
                        "clean_novel":c["novel"] if c else None,
                        "native_entered":n["entered"] if n else None,
                        "native_offset":n["offset"] if n else None,
                        "training_matching_positions":len(matches),
                        "training_matching_articles":len({r["article"] for r in matches.values()}),
                        "training_matching_labels":dict(Counter(r["label"] for r in matches.values()))})
    write(output,"evaluation-funnel.json",{
       "role":"one source position per typed family/input condition; clean/noisy never summed as support; original and simulated readings separated",
       "unique_source_positions":len({source_key(r) for r in decisions}),
       "by_split_group_character_input":{":".join(k):dict(v) for k,v in group_counters.items()},
       "rows":len(records),"by_split_character":{s+":"+c:{**dict(counts),
           "articles":{n:len(v) for n,v in articles[s,c].items()}} for (s,c),counts in counters.items()},
       "reading_control_used_for_safety":False,"new_natural_articles_added":0})
    (output/"evaluation-funnel.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records))
    reference=review_reference(config,decisions,output,log)
    log.emit("EVALUATION FUNNEL "+json.dumps({s+":"+c:dict(v) for (s,c),v in counters.items() if s=="dev"},ensure_ascii=False))
    return {"summary":str(output/"evaluation-funnel.json"),"positions":str(output/"evaluation-funnel.jsonl"),"training_review":reference}

def reading_control_summary(output,normal,control,identity):
    normal={key(r):r for r in normal if r.get("reading_evidence")!="outside_family" and r["split"] in ("dev","test") and r.get("input_view","source")=="source"}
    counters=defaultdict(Counter)
    for r in normal.values():
        label=r["split"]+":"+r["label"]
        counters[label]["normalized_captured_all"]+=1
        counters[label]["normalized_correct_all"]+=r["baseline"]==r["label"]
    for r in control:
        base=normal.get(key(r))
        label=r["split"]+":"+r["label"]
        counters[label]["control_captured"]+=1
        counters[label]["control_correct"]+=r["baseline"]==r["label"]
        counters[label]["paired"]+=base is not None
        if base is not None:
            counters[label]["normalized_correct"]+=base["baseline"]==base["label"]
            counters[label]["original_reading_differs"]+=r.get("reading",{}).get("changed",False)
    summary={"role":"original dictionary-inferred reading control; not human keystroke gold; never used for training, novelty or safety",
             "identity":identity,"rows":len(control),"safety_support":0,
             "by_split_character":{k:dict(v) for k,v in counters.items()}}
    write(output,"reading-control-summary.json",summary)
    return summary

def reliability(rows,probabilities,groups):
    bins=(0,.5,.8,.9,.95,.99,1.0000001)
    values=defaultdict(Counter)
    for r,p in zip(rows,probabilities):
        group=groups[r["group"]];at=max(range(len(p)),key=p.__getitem__);confidence=p[at]
        i=next(i for i in range(len(bins)-1) if bins[i]<=confidence<bins[i+1])
        k=group["id"],group["characters"][at],i
        values[k]["total"]+=1;values[k]["correct"]+=group["characters"][at]==r["label"]
    return [{"group":g,"prediction":c,"confidence_min":bins[i],"confidence_max":min(1,bins[i+1]),
             **dict(v),"accuracy":v["correct"]/v["total"]} for (g,c,i),v in sorted(values.items())]
