"""Document-held-out, reading-aware character contexts. Original code, MIT."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import json, re
from .corpus import HAN, MARKER, canonical, cut_tokens, load_training
from .readings import Lexicon, query_for_reading, reading
from .context_diagnostics import reading_record,source_record
from .source_training import committed_records, validation_identity

BOUNDARY = "<B>"
MASK = "<MASK>"


def family_index(groups):
    from .context_groups import FamilyIndex
    return FamilyIndex(groups)


def window(text, position, radius):
    """Only supplied characters are visible; padding never reads future text."""
    left = list(text[max(0, position-radius):position])
    right = list(text[position+1:position+radius+1])
    return [BOUNDARY]*(radius-len(left)) + left + [MASK] + right + [BOUNDARY]*(radius-len(right))


def signature(row):
    return str(row["group"]) + ":" + json.dumps(row["context"], ensure_ascii=False, separators=(",", ":"))


def document_split(body, seed, fractions):
    # Identical prose always shares a split, independently of source/ID/order.
    value = int(sha256((str(seed) + "\0" + body).encode()).hexdigest()[:16], 16) / 2**64
    return "train" if value < fractions[0] else "dev" if value < sum(fractions[:2]) else "test"


def runs(cut):
    """GPT token boundaries retained for reading inference; names/mixed words seal."""
    cut = "\n".join(line for line in cut.splitlines() if not line.lstrip().startswith("#"))
    cut = MARKER.sub("。", cut)
    words = []
    for kind, token in cut_tokens(cut):
        if kind == "space":
            continue
        if kind == "word" and HAN.fullmatch(token):
            words.append(token)
        else:
            if words:
                yield words
                words = []
    if words:
        yield words


def redact_cut(record, review):
    # Map original source offsets into the reviewed GPT-cut representation.
    from .corpus_statistics import source_positions
    cut = record["cut"]
    positions = source_positions(record["text"], cut)
    spans = []
    for span in review.get("unigram_only", []):
        start, end = span["start"], span["end"]
        if record["text"][start:end] != span["text"]:
            raise ValueError("Stale context exclusion: " + record["id"])
        spans.append((positions[start], positions[end-1]+1))
    for start, end in sorted(spans, reverse=True):
        cut = cut[:start] + "。" + cut[end:]
    return cut


def eligible_positions(words, lexicon, groups, index, counts):
    text = "".join(words)
    try:
        segments = lexicon.segment(text)
    except ValueError:
        # Missing dictionary symbols are barriers to automatic reading labels.
        counts["unreadable_runs"] += 1
        return []
    output = []
    standalone = set()
    cursor = 0
    for word in words:
        if len(word) == 1:
            standalone.add(cursor)
        cursor += len(word)
    for piece in segments:
        entries = lexicon.words[piece["text"]]
        for at, char in enumerate(piece["text"]):
            choices=index.source_candidates(char,piece["query"][2*at:2*at+2])
            if not choices:continue
            group=choices[0]
            expected = query_for_reading(groups[group]["reading"])
            alternatives = {q[2*at:2*at+2] for q, _ in entries}
            selected = piece["query"][2*at:2*at+2]
            # Whole-word alternatives admit reasonable input aliases. Single
            # characters need the preferred inferred reading, not any sense.
            accepted = expected in alternatives if len(piece["text"]) > 1 else selected == expected
            evidence = "preferred_or_whole_word"
            if (not accepted and len(piece["text"]) == 1 and piece["start"] in standalone
                    and groups[group].get("standalone_neutral_alias", False)
                    and groups[group]["reading"].endswith("˙") and expected in alternatives):
                # GPT singleton boundaries offer weak particle evidence only.
                # Keep this uncertainty explicit; never override a different
                # reading inside an independently recognized lexical word.
                accepted = True
                evidence = "weak_standalone_neutral_alias"
                counts["weak_neutral_alias:" + char] += 1
            if not accepted:
                counts["deferred_reading:" + char] += 1
                continue
            if len(alternatives) > 1:
                counts["inferred_ambiguous:" + char] += 1
            output.append((piece["start"]+at, group, evidence))
    return output


def prepare(config, output, log):
    cfg = config["context_model"]
    groups = cfg["groups"]
    index = family_index(groups)
    env = SimpleNamespace(config=config, output=output, log=log,
                          path=lambda p: Path(p), resolve_string=lambda p: p)
    load_training(env)  # Reuse original/cut/JSONL and 131-overlap guards.
    records = [{"id": "ai/" + a["id"], "text": a["text"], "cut": a["cut"], "source": "ai2300"}
               for a in env.training_articles]
    if len(records) != cfg["expected_ai_articles"]:
        raise ValueError("Unexpected AI training population")
    notices = []
    source_identity = None
    raw = cfg.get("source_corpus")
    if raw:
        if not cfg.get("corpus_revision"):
            raise ValueError("OpenData requires a fixed corpus_revision")
        revision, extra, reviews, notices = committed_records(raw, cfg["corpus_revision"])
        source_identity = {"path": raw, "commit": revision, "articles": len(extra)}
        _, forbidden = validation_identity(config["validation"])
        for row in extra:
            body = canonical(row["cut"])
            if any(body[i:i+20] in forbidden for i in range(max(0, len(body)-19))):
                raise ValueError("OpenData/validation overlap: " + row["id"])
            records.append({**row, "id": "opendata/" + row["id"],
                            "cut": redact_cut(row, reviews[row["id"]]), "source": "opendata"})
    elif cfg.get("corpus_revision"):
        raise ValueError("corpus_revision without source_corpus")
    lexicon = Lexicon(Path(config["reference_database"]),
                      reading_frequencies=Path(config["validation"]["reading_frequencies"]),
                      overrides=Path(config["validation"]["reading_overrides"]))
    rows = []
    docs = []
    counts = Counter()
    policy = None
    if cfg.get("label_rules"):
        from .context_labels import LabelPolicy
        policy = LabelPolicy(lexicon, groups, json.loads(Path(cfg["label_rules"]).read_text()), config["raw_lexicon"]["mappings"])
        training = [{**r, "split": document_split(canonical(r["text"]), cfg["seed"], cfg["split"])}
                    for r in records if document_split(canonical(r["text"]), cfg["seed"], cfg["split"]) == "train"]
        training = list({canonical(r["text"]):r for r in training}.values())
        policy.learn(training, runs)
        (output/"label-role-evidence.json").write_text(json.dumps(policy.learned,ensure_ascii=False,indent=2)+"\n")
    noise_documents = []
    label_reviews = []
    seen = set()
    fractions = cfg["split"]
    if len(fractions) != 3 or any(v <= 0 for v in fractions) or abs(sum(fractions)-1) > 1e-9:
        raise ValueError("Context split must be three positive fractions summing to 1")
    for number, row in enumerate(records, 1):
        body = canonical(row["text"])
        fingerprint = sha256(body.encode()).hexdigest()
        split = document_split(body, cfg["seed"], fractions)
        duplicate = fingerprint in seen
        seen.add(fingerprint)
        docs.append({"id": row["id"], "source": row["source"], "sha256": fingerprint,
                     "split": split, "duplicate": duplicate})
        if not duplicate:
            article_decision_start=len(label_reviews)
            noise_runs = []
            for run, words in enumerate(runs(row["cut"])):
                text = "".join(words)
                if policy is None:
                    accepted = eligible_positions(words, lexicon, groups, index, counts)
                    queries = None
                else:
                    try:
                        pieces = lexicon.segment(text)
                    except ValueError:
                        counts["unreadable_runs"] += 1
                        for position,char in enumerate(text):
                            for group in index.by_character.get(char,[]):
                                label_reviews.append({"article":row["id"],"source":row["source"],"split":split,
                                    "run":run,"position":position,"group":group,"character":char,"input_view":"source",
                                    "source_word":None,**source_record(policy,words,position),
                                    "source_context":text[max(0,position-8):position]+"["+char+"]"+text[position+1:position+9],
                                    "evidence":None,"deferred":"unreadable_run",
                                    "reading":reading_record(None,None,groups[group],None)})
                        continue
                    joined = "".join(piece["query"] for piece in pieces)
                    queries = [joined[i:i+2] for i in range(0,len(joined),2)]
                    source_queries = list(queries)
                    accepted = []
                    run_decisions = {}
                    for piece in pieces:
                        for local,char in enumerate(piece["text"]):
                            if char not in index.by_character:continue
                            position=piece["start"]+local
                            initial_query=source_queries[position]
                            source_piece=policy.source_aligned_piece(words,position,piece)
                            if source_piece is not None:
                                offset=2*(position-source_piece["start"])
                                resolved=source_piece["query"][offset:offset+2]
                                source_queries[position]=resolved;queries[position]=resolved
                            choices=index.source_candidates(char,source_queries[position]) if source_piece is not None else []
                            for group in choices or index.by_character[char]:
                                evidence,reason=policy.label(words,position,source_piece,groups[group]) if choices else (None,"unresolved_source_token_reading" if source_piece is None else "unconfigured_source_reading")
                                actual=query_for_reading(groups[group]["reading"]) if evidence else source_queries[position]
                                decision={"article":row["id"],"source":row["source"],"split":split,"run":run,
                                          "position":position,"group":group,"character":char,"input_view":"source",
                                          "source_word":source_piece["text"] if source_piece else None,"initial_source_word":piece["text"],**source_record(policy,words,position),
                                          "source_context":text[max(0,position-8):position]+"["+char+"]"+text[position+1:position+9],
                                          "evidence":evidence,"deferred":reason,
                                          "reading":reading_record(source_queries[position],actual,groups[group],evidence)}
                                decision["reading"].update(lexicon_initial_query=initial_query,
                                    lexicon_initial_reading=reading(initial_query),
                                    source_token_aligned=len(index.by_character[char])>1,
                                    source_token_reading_corrected=initial_query!=source_queries[position])
                                label_reviews.append(decision)
                                if evidence:
                                    run_decisions[position]=decision
                                    accepted.append((position,group,evidence));queries[position]=actual
                                else:counts["deferred:"+char+":"+reason]+=1
                targets = {}
                for position, group, evidence in accepted:
                    char = text[position]
                    weight = policy.weights[evidence] if policy else 1.0
                    record = {"article":row["id"],"source":row["source"],"split":split,
                              "run":run,"position":position,"group":group,"label":char,
                              "reading_evidence":evidence,"sample_weight":weight,"view":"clean","input_view":"source",
                              "context":window(text,position,cfg["radius"])}
                    if policy:record["reading"]=run_decisions[position]["reading"]
                    rows.append(record)
                    targets[str(position)] = {"group":group,"reading_evidence":evidence,"sample_weight":weight}
                    if policy:targets[str(position)]["reading"]=run_decisions[position]["reading"]
                    counts[split+":"+char] += 1
                    counts[split+":"+char+":"+evidence] += 1
                if queries is not None:
                    deferred = index.deferred_positions(text,queries,targets)
                    noise_runs.append({"run":run,"input_view":"source","text":text,"queries":queries,"source_queries":source_queries,"targets":targets,"deferred":deferred})
            noise_documents.append({"article":row["id"],"source":row["source"],"split":split,"input_view":"source","runs":noise_runs})
            if cfg.get("reading_confusion",{}).get("enabled") and policy is not None:
                from .context_groups import alternate_runs
                decisions={(d["run"],d["position"]):d for d in label_reviews[article_decision_start:] if d["article"]==row["id"] and d.get("input_view")=="source" and d["evidence"]}
                for input_view,alternate in alternate_runs(noise_runs,groups,index):
                    noise_documents.append({"article":row["id"],"source":row["source"],"split":split,"input_view":input_view,"runs":alternate})
                    for item in alternate:
                        for value,t in item["targets"].items():
                            position=int(value);char=item["text"][position]
                            rows.append({"article":row["id"],"source":row["source"],"split":split,"run":item["run"],"position":position,
                                         "group":t["group"],"label":char,"reading_evidence":t["reading_evidence"],"sample_weight":t["sample_weight"],
                                         "view":"clean","input_view":input_view,"reading":t["reading"],"context":window(item["text"],position,cfg["radius"])})
                            label_reviews.append({**decisions[item["run"],position],"group":t["group"],"input_view":input_view,"reading":t["reading"]})

        if number % 100 == 0 or number == len(records):
            log.progress("extract reading-aware contexts", number, len(records))
    signatures = {part: {signature(r) for r in rows if r["split"] == part}
                  for part in ("train", "dev", "test")}
    for row in rows:
        row["novel"] = (row["split"] != "train" and signature(row) not in signatures["train"]
                        and (row["split"] != "test" or signature(row) not in signatures["dev"]))
    summary = {"documents": len(docs), "unique_documents": len(seen), "examples": len(rows),
               "documents_by_source_split": dict(Counter(d["source"]+":"+d["split"] for d in docs if not d["duplicate"])),
               "counts": dict(counts), "novel_contexts": dict(Counter(r["split"] for r in rows if r["novel"])),
               "opendata": source_identity, "notices": notices, "seed": cfg["seed"],
               "split": fractions, "groups": groups, "radius": cfg["radius"],
               "reading_labels": "dictionary-inferred, not manually annotated phonetic gold",
               "holdout_role": "document holdout for this neural model; existing DB saw the training corpora",
               "input_conditions":dict(Counter(r.get("input_view","source")+":"+r["split"] for r in rows)),
               "prior_exposure": "fixed 131 and Project Key are known regression sets, never used for neural fitting"}
    if policy is not None:
        (output/"label-decisions.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in label_reviews))
        (output/"noise-documents.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in noise_documents))
        summary["label_policy"] = {"rules":cfg["label_rules"],"training_only_roles":True,
                                    "decisions":dict(Counter((r["evidence"] or "deferred") for r in label_reviews))}
    (output/"dataset.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False)+"\n" for r in rows))
    (output/"documents.json").write_text(json.dumps(docs, ensure_ascii=False, indent=2)+"\n")
    (output/"dataset-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n")
    for split in ("train", "dev", "test"):
        for group_id,group in enumerate(groups):
            if not any(r["split"] == split and r["group"]==group_id for r in rows):
                raise ValueError("Empty split/family: " + split + "/" + group["id"])
    return rows, summary
