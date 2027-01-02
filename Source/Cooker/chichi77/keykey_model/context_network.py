"""Small randomly initialized context CNN; torch is optional outside ML actions (MIT)."""
import torch
from torch import nn
from .context_data import BOUNDARY, MASK

SPECIAL = [BOUNDARY, "<UNK>", MASK]


def vocabulary(rows):
    return SPECIAL + sorted({c for r in rows if r["split"] == "train" for c in r["context"]} - set(SPECIAL))


def encode(rows, vocab, groups):
    index = {c: i for i, c in enumerate(vocab)}
    x = torch.tensor([[index.get(c, 1) for c in r["context"]] for r in rows], dtype=torch.long)
    g = torch.tensor([r["group"] for r in rows], dtype=torch.long)
    y = torch.tensor([groups[r["group"]]["characters"].index(r["label"]) if r["label"] in groups[r["group"]]["characters"] else -100 for r in rows], dtype=torch.long)
    return x, g, y


class ContextNet(nn.Module):
    def __init__(self, vocab_size, groups, radius, embedding=64, channels=64, hidden=192, dropout=0.2):
        super().__init__()
        self.groups = groups
        self.embedding = nn.Embedding(vocab_size, embedding, padding_idx=0)
        self.convolutions = nn.ModuleList([nn.Conv1d(embedding, channels, width, padding=width//2) for width in (3, 5)])
        self.shared = nn.Sequential(nn.Linear((2*radius+1)*embedding+2*channels, hidden),
                                    nn.GELU(), nn.Dropout(dropout))
        self.heads = nn.ModuleList([nn.Linear(hidden, len(g["characters"])) for g in groups])
        self.radius = radius

    def forward(self, x, group):
        e = self.embedding(x)
        local = torch.cat([torch.relu(conv(e.transpose(1, 2))).amax(dim=2) for conv in self.convolutions], dim=1)
        h = self.shared(torch.cat([e.flatten(1), local], dim=1))
        width = max(len(g["characters"]) for g in self.groups)
        result = h.new_full((len(x), width), -1e9)
        for i, head in enumerate(self.heads):
            mask = group == i
            if mask.any():
                result[mask, :len(self.groups[i]["characters"])] = head(h[mask])
        return result


def probabilities(model, rows, vocab, groups, batch_size=1024):
    if not rows:
        return []
    x, g, _ = encode(rows, vocab, groups)
    result = []
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(rows), batch_size):
            result.extend(infer_logits(model, x[start:start+batch_size], g[start:start+batch_size]).softmax(-1).tolist())
    return [p[:len(groups[r["group"]]["characters"])] for p, r in zip(result, rows)]


def load_checkpoint(path):
    # Only tensors and primitive metadata; no arbitrary pickled model classes.
    value = torch.load(path, map_location="cpu", weights_only=True)
    model = ContextNet(len(value["vocabulary"]), value["groups"], value["radius"], **value["network"])
    model.load_state_dict(value["state_dict"], strict=True)
    model.inference_bias = value.get("inference_bias")
    model.temperatures = value.get("temperatures")
    model.eval()
    return model, value


def infer_logits(model, x, groups):
    logits = model(x, groups)
    bias = getattr(model,"inference_bias",None)
    if bias is not None:
        for i,values in enumerate(bias):
            mask = groups==i
            logits[mask,:len(values)] -= logits.new_tensor(values)
    temperatures = getattr(model,"temperatures",None)
    if temperatures is not None:
        logits = logits/logits.new_tensor(temperatures)[groups,None]
    return logits
