"""Retained model rules; original Chui-Ping Cheng MIT code, modular Python port."""
from __future__ import annotations
from collections import Counter,defaultdict
import re
from pathlib import Path
from .logging import digest
from .segmentation import DatabaseLexicon
def training_support(pool, extra_words, env):
    """Count typed surface evidence by document; never call it token counts."""
    frames = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for row in pool.values():
        right = row['current']
        frames[row['root']][row['previous']][right[0]].add(right)
    matcher = re.compile('[' + re.escape(''.join(sorted(frames))) + ']')
    counts, extra_counts = Counter(), Counter()
    lengths = sorted({len(w) for w in extra_words})
    sources = []
    for path, records in env.training_groups:
        articles = 0
        for record in records:
            text = re.sub(r'〖[^〗]*〗|⟦[^⟧]*⟧', '\n', record['text'])
            found = set()
            for match in matcher.finditer(text):
                at = match.start()
                for left, initials in frames[match.group()].items():
                    if not text.startswith(left, at):
                        continue
                    boundary = at + len(left)
                    if boundary >= len(text):
                        continue
                    for right in initials.get(text[boundary], ()):
                        if text.startswith(right, boundary):
                            found.add((left, right))
            counts.update(found)
            # Count exact lexical strings once per document. Inline names were
            # already replaced by newlines and never bridge a training edge.
            extra_found = set()
            for at, char in enumerate(text):
                if not ('\u3400' <= char <= '\u9fff'):
                    continue
                for size in lengths:
                    word = text[at:at+size]
                    if word in extra_words:
                        extra_found.add(word)
            extra_counts.update(extra_found)
            articles += 1
            if articles%100==0:env.log.progress('surface evidence '+path.stem,articles,len(records))
        sources.append({'file': str(path), 'articles': articles, 'sha256': digest(path)})
    statistics=getattr(env,"source_statistics",None)
    if statistics is not None:
        candidates={(row["previous"],row["current"]) for row in pool.values()}
        counts.update({pair:n for pair,n in statistics.pair_documents.items() if pair in candidates})
        extra_counts.update({word:statistics.ordinary_documents.get(word,0) for word in extra_words})
        sources.append({"source_id":statistics.metadata["source_id"],"articles":statistics.metadata["articles"],
                        "payload_sha256":statistics.metadata["payload_sha256"],"method":"counted GPT boundaries"})
    return counts, sources, extra_counts

def boundary_training_support(rows, base_path, env):
    """Reuse the existing base segmenter to reject prefix/suffix fragments."""
    pairs=defaultdict(list)
    for row in rows:
        pair=(row['previous'],row['current'])
        if pair not in pairs[row['surface']]:pairs[row['surface']].append(pair)
    if not pairs:
        return Counter(),{'tested_pairs':0,'sources':[]}
    lexicon=DatabaseLexicon(base_path,set())
    sizes=sorted({len(word) for word in pairs});initials={word[0] for word in pairs}
    counts=Counter();sources=[];failed_runs=0
    for path, records in env.training_groups:
        articles=0
        for record in records:
            text=re.sub(r'〖[^〗]*〗|⟦[^⟧]*⟧','\n',record['text']);found=set()
            for run_match in re.finditer(r'[\u3400-\u9fff]+',text):
                run=run_match.group();matches=[]
                for start,char in enumerate(run):
                    if char not in initials:continue
                    for size in sizes:
                        word=run[start:start+size]
                        if word in pairs:matches.append((start,word))
                if not matches:continue
                try:tokens=lexicon.segment(run)
                except ValueError:
                    failed_runs+=1;continue
                boundaries={0,len(run)}
                for token in tokens:boundaries.add(token.start);boundaries.add(token.start+len(token.word))
                for start,word in matches:
                    end=start+len(word)
                    if start not in boundaries or end not in boundaries:continue
                    for left,right in pairs[word]:
                        if start+len(left) in boundaries:found.add((left,right))
            counts.update(found);articles+=1
            if articles%100==0:env.log.progress('boundary evidence '+path.stem,articles,len(records))
        sources.append({'file':str(path),'articles':articles,'sha256':digest(path)})
    statistics=getattr(env,'source_statistics',None)
    if statistics is not None:
        candidates={pair for values in pairs.values() for pair in values}
        counts.update({pair:n for pair,n in statistics.pair_documents.items() if pair in candidates})
        sources.append({'source_id':statistics.metadata['source_id'],'articles':statistics.metadata['articles'],
                        'payload_sha256':statistics.metadata['payload_sha256'],'method':'counted GPT boundaries'})
    return counts,{'tested_pairs':sum(len(v) for v in pairs.values()),'supported_pairs':len(counts),
        'failed_runs_skipped':failed_runs,'sources':sources,
        'segmenter_sha256':digest(Path(__file__).with_name('segmentation.py')),
        'base_sha256':digest(base_path),'support_counts':[{'previous':a,'current':b,'documents':n} for (a,b),n in sorted(counts.items())]}
