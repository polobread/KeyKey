"""Compare models with explicitly different supported families (MIT)."""
from copy import deepcopy

def mapping(saved, groups):
    found={g["id"]:i for i,g in enumerate(saved["groups"])}
    result={};used=set()
    for i,g in enumerate(groups):
        if g["id"] in found:
            j=found[g["id"]];old=saved["groups"][j]
            if any(old[k]!=g[k] for k in ("characters","reading")):
                if saved["thresholds"][old["id"]]["confidence"]<=1:
                    raise ValueError("Changed meaning/reading of active reference family: "+g["id"])
                continue
            result[i]=j;used.add(j)
    for j,g in enumerate(saved["groups"]):
        if j not in used and saved["thresholds"][g["id"]]["confidence"]<=1:
            raise ValueError("Reference model has undeclared active family: "+g["id"])
    return result


def compatible(saved,cfg):
    mapping(saved,cfg["groups"])
    return saved["radius"]==cfg["radius"]

def predict(model,rows,saved,groups):
    from .context_network import probabilities
    indices=mapping(saved,groups)
    selected=[(i,{**r,"group":indices[r["group"]]}) for i,r in enumerate(rows) if r["group"] in indices]
    values=probabilities(model,[r for i,r in selected],saved["vocabulary"],saved["groups"])
    result=[[0.0]*len(groups[r["group"]]["characters"]) for r in rows]
    for (i,_),p in zip(selected,values):result[i]=p
    return result

def thresholds(saved,groups):
    supported=mapping(saved,groups)
    return {g["id"]:deepcopy(saved["thresholds"][g["id"]]) if i in supported
            else {"confidence":1.01,"margin":1.0} for i,g in enumerate(groups)}
