"""Explicit article rosters, GPT boundaries and line/document evidence (MIT)."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import glob,json,re,unicodedata
from .names import name_marker_parts
HAN_CHARS='\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af'
HAN=re.compile(f'^[{HAN_CHARS}]+$')
SPLIT=re.compile(f'[{HAN_CHARS}]+|\\s+|[^{HAN_CHARS}\\s]+')
MARKER=re.compile(r'〖([^〖〗⟦⟧\r\n]+)〗|⟦([^〖〗⟦⟧\r\n]+)⟧')
def cut_tokens(text):
    """Keep GPT whitespace tokens whole; punctuation alone creates boundaries.

    In-word connectors in identifiers are not sentence punctuation. Unsupported
    mixed-script words must remain whole omission barriers, never Han fragments.
    """
    # Format controls have no lexical reading; source/cut fidelity is checked
    # before this derived token view is used. Original files stay untouched.
    text=''.join(c for c in text if unicodedata.category(c)!='Cf')
    start=None
    for i,char in enumerate(text):
        connector=(char in "-_./@'’" and i>0 and i+1<len(text)
                   and text[i-1].isalnum() and text[i+1].isalnum()
                   and not (HAN.fullmatch(text[i-1]) and HAN.fullmatch(text[i+1]))
                   and not (char=="." and (HAN.fullmatch(text[i-1]) or HAN.fullmatch(text[i+1]))))
        name=unicodedata.name(char,'')
        layout_dash=(name.startswith('BOX DRAWINGS ') and 'HORIZONTAL' in name and 'VERTICAL' not in name)
        boundary=(char in "\r\n" or layout_dash or (unicodedata.category(char).startswith('P') and not connector))
        if char.isspace() or boundary:
            if start is not None:
                yield 'word',text[start:i];start=None
            yield ('boundary' if boundary else 'space'),char
        elif start is None:start=i
    if start is not None:yield 'word',text[start:]

def canonical(text):return MARKER.sub(lambda m:m[1] or m[2],text).replace(' ','')
def parse_cut(text):
    name_marker_parts(text,'segmented corpus')
    plain_index=0;cursor=0;names=[];runs=[];words=[];starts=True
    def seal(ends):
        nonlocal words
        if words:runs.append((words,starts,ends));words=[]
    def fragment(value):
        nonlocal plain_index,starts
        for hit in SPLIT.finditer(value):
            token=hit[0];length=len(token.replace(' ',''))
            if HAN.fullmatch(token):words.append((token,plain_index,plain_index+length))
            elif not token.isspace():seal(True);starts=True
            plain_index+=length
    for hit in MARKER.finditer(text):
        fragment(text[cursor:hit.start()]);seal(False)
        name=hit[1] or hit[2];size=len(name.replace(' ',''));names.append((plain_index,plain_index+size,name))
        plain_index+=size;starts=False;cursor=hit.end()
    fragment(text[cursor:]);seal(True)
    if plain_index!=len(canonical(text)):raise ValueError('Invalid marked corpus projection')
    return runs,names

def edges(runs):
    for words,starts,ends in runs:
        if starts:yield '',words[0][0]
        yield from ((a[0],b[0]) for a,b in zip(words,words[1:]))
        if ends:yield words[-1][0],''

def load_training(env):
    articles=[];ids=set();registered_paths=set();groups=[]
    holdouts={};holdout_passages={}
    validation=env.config.get('validation',{})
    if validation.get('glob'):
        for item in sorted(map(Path,glob.glob(env.resolve_string(validation['glob'])))):
            text=canonical('\n'.join(line for line in item.read_text().splitlines() if not line.lstrip().startswith('#')))
            if text:holdouts[text]=str(item)
            for start in range(max(0,len(text)-19)):holdout_passages.setdefault(text[start:start+20],str(item))
    source_ids=set()
    for source in env.config['training_sources']:
        identifier=source.get('id','')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',identifier) or identifier in source_ids:raise ValueError('Invalid or duplicate training source ID: '+identifier)
        source_ids.add(identifier)
        if source.get('role')!='training':raise ValueError('Every training source must declare role=training')
        pattern=env.resolve_string(source['glob']);paths=sorted(map(Path,glob.glob(pattern)))
        env.log.emit(f'ROSTER {source["id"]}: {len(paths)} files; pattern={pattern}')
        if not paths:raise ValueError('Empty training roster: '+pattern)
        records={}
        if source.get('prose_jsonl'):
            prose=env.path(source['prose_jsonl'])
            for line in prose.read_text().splitlines():
                if line.strip():
                    row=json.loads(line);identifier=row['prompt_id']
                    if identifier in records:raise ValueError('Duplicate prose ID: '+identifier)
                    records[identifier]=row
        group_records=[]
        for path in paths:
            identifier=path.stem
            if path.resolve() in registered_paths or identifier in ids:raise ValueError('Duplicate training article: '+str(path))
            if identifier.startswith('tw-corpus-'):raise ValueError('Validation article in training roster: '+str(path))
            ids.add(identifier);registered_paths.add(path.resolve());cut=path.read_text()
            if source.get('original_directory'):
                original=env.path(source['original_directory'])/path.name
                if canonical(original.read_text())!=canonical(cut):raise ValueError('Segmented text changed original characters: '+str(path))
            row=records.get(identifier)
            if records and row is None:raise ValueError('Missing registered prose: '+identifier)
            text=row['text'] if row else '\n'.join(canonical(line) for line in cut.splitlines() if not line.lstrip().startswith('#'))
            projected=canonical(text)
            if projected in holdouts:raise ValueError('Training/validation article overlap: '+str(path)+' / '+holdouts[projected])
            for start in range(max(0,len(projected)-19)):
                passage=projected[start:start+20]
                if passage in holdout_passages:raise ValueError('Training/validation 20-character overlap: '+str(path)+' / '+holdout_passages[passage]+' / '+passage)
            group_records.append({'prompt_id':identifier,'text':text})
            articles.append({'id':identifier,'path':path,'cut':cut,'text':text})
            if len(articles)%100==0:env.log.progress('read training articles',len(articles),sum(len(glob.glob(env.resolve_string(s['glob']))) for s in env.config['training_sources']))
        frozen=env.output/'corpus'/f'{source["id"]}.jsonl'
        frozen.parent.mkdir(parents=True,exist_ok=True)
        frozen.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in group_records))
        groups.append((frozen,group_records))
    env.training_articles=articles;env.training_groups=groups
    return {'articles':len(articles),'sources':len(groups)}

def collect(env):
    seen=set();counts=Counter();documents=Counter();examples={}
    for index,article in enumerate(env.training_articles,1):
        here=set()
        for line_number,line in enumerate(article['cut'].splitlines(),1):
            if not line.strip() or line.lstrip().startswith('#'):continue
            runs,names=parse_cut(line)
            if not runs and not names:continue
            signature=canonical(line),tuple(names)
            if signature in seen:continue
            seen.add(signature)
            for pair in edges(runs):
                counts[pair]+=1;here.add(pair);examples.setdefault(pair,(article['id'],line_number))
        documents.update(here)
        if index%100==0 or index==len(env.training_articles):env.log.progress('count Bigram evidence',index,len(env.training_articles))
    env.ai_pairs=counts.copy()
    from .corpus_statistics import configured
    statistics=configured(env)
    if statistics is not None:
        counts.update(statistics.text_pairs);documents.update(statistics.pair_documents)
        for pair in statistics.text_pairs:examples.setdefault(pair,(statistics.metadata['source_id'],0))
    target=env.output/'corpus/pairs.jsonl'
    with target.open('x') as stream:
        for (a,b),n in sorted(counts.items()):stream.write(json.dumps([a,b,n,documents[a,b],*examples[a,b]],ensure_ascii=False,separators=(',',':'))+'\n')
    env.pairs=counts
    return {'pairs':len(counts),'unique_lines':len(seen),'observations':sum(counts.values()),
            'counted_source_articles':statistics.metadata['articles'] if statistics is not None else 0}
