"""Portable float32 export, with explicit calibration and content identity (MIT)."""
from pathlib import Path
import json,math
from .logging import digest
from .readings import query_for_reading

def export(checkpoint,saved,output,policy):
    if saved.get("format")!=1 or saved.get("initialization")!="random; no external pretrained weights":
        raise ValueError("Only recorded from-scratch checkpoints can be exported")
    groups=[{k:g[k] for k in ("id","characters","reading")} | {"query":query_for_reading(g["reading"])} for g in saved["groups"]]
    weights={}
    for name,tensor in saved["state_dict"].items():
        values=tensor.detach().cpu().float().flatten().tolist()
        if any(not math.isfinite(v) for v in values):raise ValueError("Nonfinite tensor: "+name)
        weights[name]={"shape":list(tensor.shape),"values":values}
    shared=len({c for g in groups for c in g["characters"]})<sum(len(g["characters"]) for g in groups)
    payload={"format":"chichi77-context-v2" if shared else "chichi77-context-v1","source_checkpoint_sha256":digest(checkpoint),
             "dataset_sha256":saved["dataset_sha256"],"radius":saved["radius"],
             "vocabulary":saved["vocabulary"],"groups":groups,"network":saved["network"],
             "inference_bias":saved.get("inference_bias") or [[0.0]*len(g["characters"]) for g in groups],
             "temperatures":saved.get("temperatures") or [1.0]*len(groups),
             "thresholds":saved["thresholds"],"policy":{"settle":policy["settle"],"buffer":policy["buffer"]},"weights":weights}
    output=Path(output)
    output.write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
    manifest={"format":payload["format"],"file":str(output),"sha256":digest(output),"bytes":output.stat().st_size,
              "source_checkpoint_sha256":payload["source_checkpoint_sha256"],"dataset_sha256":payload["dataset_sha256"],
              "parameters":sum(len(t["values"]) for t in weights.values()),"groups":[g["id"] for g in groups],
              "thresholds":payload["thresholds"],"integrity":"Python verifies file SHA before and after native execution; Rust validates schema, shapes, finite values and identities"}
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    return manifest
