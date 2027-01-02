"""Development-only prior-strength/temperature fitting with recall protection (MIT)."""
from collections import defaultdict
import math
import torch


def macro_weights(rows):
    masses=defaultdict(float)
    for row in rows:
        masses[row.get("view","clean"),row["group"],row["label"]]+=row.get("sample_weight",1.0)
    if not masses or any(v<=0 for v in masses.values()):
        raise ValueError("Calibration strata need positive evidence mass")
    return [row.get("sample_weight",1.0)/masses[row.get("view","clean"),row["group"],row["label"]]/len(masses)
            for row in rows]


def validate_spec(spec):
    if not spec["prior_scales"] or 0.0 not in spec["prior_scales"]:
        raise ValueError("Calibration grid must include no prior correction")
    if not spec["temperatures"] or 1.0 not in spec["temperatures"]:
        raise ValueError("Calibration grid must include temperature 1")
    if any(not math.isfinite(v) or not 0<=v<=1 for v in spec["prior_scales"]):
        raise ValueError("Prior scales must be finite in [0,1]")
    if any(not math.isfinite(v) or v<=0 for v in spec["temperatures"]):
        raise ValueError("Temperatures must be positive and finite")


def fit(raw_logits, group_ids, labels, rows, groups, base_bias, spec):
    """Fit all groups by the same rule; never sees training/test/131 decisions."""
    validate_spec(spec)
    if any(r["split"]!="dev" for r in rows):
        raise ValueError("Probability fitting requires development rows only")
    if not len(rows) or len(rows)!=len(raw_logits):
        raise ValueError("Calibration rows/logits mismatch")
    if not torch.isfinite(raw_logits).all():
        raise ValueError("Non-finite development logits")
    trials={}
    scales=[]
    temperatures=[]
    corrected=raw_logits.clone()
    for group_id,group in enumerate(groups):
        positions=(group_ids==group_id).nonzero().flatten()
        if not len(positions):
            raise ValueError("No development evidence for "+group["id"])
        subset=[rows[int(p)] for p in positions]
        logits=raw_logits[positions,:len(group["characters"])]
        targets=labels[positions]
        bias=logits.new_tensor(base_bias[group_id])
        if len(bias)!=len(group["characters"]) or not torch.isfinite(bias).all():
            raise ValueError("Invalid training prior bias")
        strata=defaultdict(list)
        for j,row in enumerate(subset):
            strata[row.get("view","clean"),row["label"]].append(j)
        raw_guess=logits.argmax(-1)
        raw_counts={key:int((raw_guess[index]==targets[index]).sum()) for key,index in strata.items()}
        values=[]
        best=None
        for scale in spec["prior_scales"]:
            for temperature in spec["temperatures"]:
                transformed=(logits-float(scale)*bias)/float(temperature)
                loss=torch.nn.functional.cross_entropy(transformed,targets,reduction="none")
                macro=0.0
                counts={}
                guess=transformed.argmax(-1)
                for key,index in strata.items():
                    evidence=loss.new_tensor([subset[j].get("sample_weight",1.0) for j in index])
                    macro+=(loss[index]*evidence).sum().item()/evidence.sum().item()/len(strata)
                    counts[key]=int((guess[index]==targets[index]).sum())
                allowed=all(counts[key]>=raw_counts[key] for key in strata)
                record={"prior_scale":float(scale),"temperature":float(temperature),
                        "macro_nll":macro,"micro_nll":loss.mean().item(),"allowed":allowed,
                        "correct_by_view_character":{view+":"+char:{"total":len(index),"raw":raw_counts[view,char],
                                                                  "calibrated":counts[view,char]} for (view,char),index in strata.items()}}
                values.append(record)
                rank=(macro,abs(float(temperature)-1.0),float(scale),float(temperature))
                if allowed and (best is None or rank<best[0]):
                    best=(rank,record,transformed)
        if best is None:
            raise ValueError("Raw-logit fallback unexpectedly infeasible")
        chosen=best[1]
        scales.append(chosen["prior_scale"])
        temperatures.append(chosen["temperature"])
        corrected[positions,:len(group["characters"])]=best[2]
        trials[group["id"]]={"selected":chosen,"trials":values,"rows":len(subset)}
    loss=torch.nn.functional.cross_entropy(corrected,labels,reduction="none")
    score=sum(value*weight for value,weight in zip(loss.tolist(),macro_weights(rows)))
    raw_loss=torch.nn.functional.cross_entropy(raw_logits,labels,reduction="none")
    raw_score=sum(value*weight for value,weight in zip(raw_loss.tolist(),macro_weights(rows)))
    report={"role":"development-only group calibration; per-view/character recall cannot fall below raw logits",
            "spec":spec,"groups":trials,"macro_nll":score,"raw_macro_nll":raw_score,
            "prior_scales":scales,"temperatures":temperatures,
            "inference_bias":[[float(scale)*float(v) for v in values] for scale,values in zip(scales,base_bias)]}
    return report


def attach(model, result):
    model.inference_bias=result["inference_bias"]
    model.temperatures=result["temperatures"]


def evaluate_raw(model, x, group_ids, batch_size=1024):
    model.eval()
    with torch.inference_mode():
        return torch.cat([model(x[i:i+batch_size],group_ids[i:i+batch_size])
                          for i in range(0,len(x),batch_size)])
