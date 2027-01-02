"""Freeze a committed private corpus into two public aggregate TSVs (MIT)."""
from hashlib import sha1, sha256
from pathlib import Path
import csv, glob, json, re, subprocess
from .corpus import canonical
from .corpus_statistics import train_records, write_tables, load_tables, SOURCE_POLICY_VERSION, SOURCE_RULE_NAMES, source_rule_identity, source_policy_identity
from .reading_policy import ReadingPolicy
from .reading_paths import ReadingResolver
from .numbers import NumberRules
from .readings import Lexicon


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()


def validation_identity(config, resolve=lambda s:s):
    paths=sorted(map(Path,glob.glob(resolve(config['glob'])))) if config.get('glob') else []
    if config.get('expected_count') is not None and len(paths)!=config['expected_count']:
        raise ValueError('Invalid source-training validation roster')
    identity=[];passages=set()
    for path in paths:
        identity.append([path.name,digest(path)])
        text=canonical('\n'.join(line for line in path.read_text().splitlines() if not line.lstrip().startswith('#')))
        passages.update(text[i:i+20] for i in range(max(0,len(text)-19)))
    return sha256(json.dumps(identity,separators=(',',':')).encode()).hexdigest(),passages


def committed_records(root, revision):
    root=Path(root).resolve();repo=root.parent.parent
    resolved=subprocess.check_output(['git','rev-parse',revision+'^{commit}'],cwd=repo,text=True).strip()
    tree=subprocess.check_output(['git','ls-tree','-rz',resolved,'--','DataSource/OpenData'],cwd=repo)
    blobs={}
    for entry in tree.split(b'\0'):
        if not entry:continue
        info,path=entry.split(b'\t',1);mode,kind,oid=info.decode().split()
        if kind=='blob':blobs[path.decode()]=(mode,oid)
    def read(relative):
        path=repo/relative;data=path.read_bytes();mode,oid=blobs[relative]
        if mode!='100644' or sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=oid:
            raise ValueError('Source differs from committed snapshot: '+relative)
        return json.loads(data)
    prefix='DataSource/OpenData/'
    articles=sorted(p for p in blobs if re.fullmatch(r'DataSource/OpenData/[^/]+/articles/[^/]+\.json',p))
    if len(articles)!=1500:raise ValueError('Expected exactly 1,500 committed articles')
    if {p.relative_to(repo).as_posix() for p in root.glob('*/articles/*.json')}!=set(articles):
        raise ValueError('Working corpus roster differs from committed snapshot')
    snapshot=read(prefix+'gpt-cut-exclusions.json')
    reviews={row['file']:row for row in snapshot['reviews']}
    if len(reviews)!=1500 or snapshot['pending_articles']:raise ValueError('Incomplete committed annotation snapshot')
    records=[];notices=set();text_hashes=set()
    for path in articles:
        row=read(path);relative=path[len(prefix):];review=reviews[relative]
        text_hash=sha256(row['text'].encode()).hexdigest()
        if text_hash in text_hashes:raise ValueError('Duplicate source article body: '+relative)
        text_hashes.add(text_hash)
        if (not review.get('company_reviewed') or review['text_sha256']!=sha256(row['text'].encode()).hexdigest()
                or review['cut_sha256']!=sha256(row['gpt-cut-text'].encode()).hexdigest()):
            raise ValueError('Stale source annotation: '+relative)
        from .corpus_statistics import source_positions
        positions=source_positions(row['text'],row['gpt-cut-text'])
        for span in review['wordplay']:
            start,end=span['start'],span['end'];left,right=positions[start],positions[end-1]+1
            if (row['text'][start:end]!=span['text'] or row['gpt-cut-text'][left-1:right+1]!='〖'+span['text']+'〗'):
                raise ValueError('Stale wordplay span: '+relative)
        records.append({'id':relative,'text':row['text'],'cut':row['gpt-cut-text']})
        notices.add((row['host'],row['license'],row['license_url']))
    return resolved,records,reviews,[{'host':h,'license':l,'url':u} for h,l,u in sorted(notices)]


def freeze_reading_lexicon(lexicon, allowed):
    """Match the source builder's actual character/reading endpoints, not CIN fallback alone."""
    lexicon.words={word:[(query,score) for query,score in entries
        if all(query[2*i:2*i+2] in allowed.get(char,{}) for i,char in enumerate(word))]
        for word,entries in lexicon.words.items()}
    lexicon.words={word:entries for word,entries in lexicon.words.items() if entries}
    lexicon.max_length=max(map(len,lexicon.words),default=1)
    lexicon.character_fallback_readings={char:q for char,q in lexicon.character_fallback_readings.items()
        if q in allowed.get(char,{})}
    return lexicon


def raw_reading_identity(config):
    cfg=config['raw_lexicon']
    return {**{key:digest(cfg[key]) for key in ('counts','mappings','cin')},
            'supplements':[digest(item['path']) for item in cfg['supplements']]}



def trusted_reading_identity(config):
    """Freeze genuine source/override files separately from automatic observations."""
    paths={Path(config['raw_lexicon']['reading_overrides'])}
    for spec in config['lexicon_sources']:
        paths.update(map(Path,glob.glob(spec.get('glob',spec.get('path','')))))
    return [{'name':p.name,'sha256':digest(p)} for p in sorted(paths,key=lambda p:(p.name,str(p)))]

def run(args, config, cooker):
    if not args.source_corpus or not args.corpus_revision or not args.private_report_root or not args.output:
        raise ValueError('train-source requires --source-corpus, --corpus-revision, --private-report-root and --output')
    cooker=Path(cooker);repo=cooker.parents[2];root=Path(args.source_corpus).resolve();output=Path(args.output).resolve()
    report_root=Path(args.private_report_root).resolve()
    if output.exists() or not output.is_relative_to(repo/'Installer/local-builds') or output==repo/'Installer/local-builds':
        raise ValueError('Source output must be a fresh directory under Installer/local-builds')
    if report_root.exists() or not report_root.is_relative_to(root) or report_root==root:
        raise ValueError('Private report must be a fresh directory inside private corpus root')
    revision,records,reviews,notices=committed_records(root,args.corpus_revision)
    identity,passages=validation_identity(config.get('validation',{}))
    for row in records:
        text=canonical(row['cut'])
        if any(text[i:i+20] in passages for i in range(max(0,len(text)-19))):
            raise ValueError('Source/validation 20-character overlap: '+row['id'])
    rules={key:json.loads(Path(config['rules'][key]).read_text()) for key in SOURCE_RULE_NAMES}
    geo=rules['geography'];full=re.compile(geo['full_pattern']);suffix=re.compile(geo['suffix_pattern'])
    def geographic(word):return word in geo['names'] or bool(full.fullmatch(word)) or (len(word)>=geo['minimum_suffix_length'] and bool(suffix.search(word)))
    lex=Lexicon(Path(config['reference_database']),reading_frequencies=Path(config['validation']['reading_frequencies']),overrides=Path(config['raw_lexicon']['reading_overrides']))
    # Reuse the same raw source builder as the full cooker to establish which
    # character readings can actually enter its freshly rebuilt vocabulary.
    from types import SimpleNamespace
    from .raw_lexicon import read_sources
    class Quiet:
        def path(self,*args):pass
        def emit(self,*args):pass
        def progress(self,*args):pass
    bootstrap=output.parent/(output.name+'-bootstrap')
    bootstrap.mkdir(parents=True,exist_ok=False)
    env=SimpleNamespace(config=config,rules=rules,output=bootstrap,path=Path,resolve_string=str,log=Quiet())
    def write_json(name,value):
        p=bootstrap/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    env.write_json=write_json
    read_sources(env)
    allowed={w:queries for w,queries in env.raw_model.queries.items() if len(w)==1}
    freeze_reading_lexicon(lex,allowed)
    maximum=rules['unigram']['maximum_phrase_characters']
    from .training_vocabulary import local_sources, vocabulary
    exact=local_sources(env)
    _,raw_rows=env.raw_model.scores()
    vocab=vocabulary(raw_rows)
    for word,entries in lex.words.items():
        for q,p in entries:vocab.setdefault(word,{}).setdefault(q,p)
    resolver=ReadingResolver(vocab,ReadingPolicy(rules['training_readings'],geographic),exact,
                             rules['unigram']['training']['maximum_path_options'])
    stats=train_records(records,reviews,lex,maximum,NumberRules(rules['numbers']),geographic,resolver)
    company_ready=sum(stats.companies.values());company_deferred=sum(n for (_,_,co),n in stats.deferred.items() if co)
    if company_ready+company_deferred!=sum(len(r['unigram_only']) for r in reviews.values()):raise ValueError('Company observation accounting differs')
    trainer=sha256()
    for p in sorted(cooker.rglob('*.py')):
        trainer.update(p.relative_to(cooker).as_posix().encode());trainer.update(p.read_bytes())
    metadata={'source_policy_version':SOURCE_POLICY_VERSION,'source_policy_sha256':source_policy_identity(),'source_id':'opendata-1500','articles':len(records),'source_revision':revision,
              'source_annotations_sha256':digest(root/'gpt-cut-exclusions.json'),
              'trainer_sha256':trainer.hexdigest(),'validation_identity':identity,
              'maximum_phrase_characters':maximum,'reading_database_sha256':digest(config['reference_database']),
              'reading_overrides_sha256':digest(config['raw_lexicon']['reading_overrides']),
              'reading_frequencies_sha256':digest(config['validation']['reading_frequencies']),
              'raw_reading_source_sha256':raw_reading_identity(config),
              'trusted_reading_sources_sha256':trusted_reading_identity(config),
              'rule_sha256':source_rule_identity(config['rules']),
              'attribution':notices,'counting':'each retained GPT token/edge occurrence; per-reading and per-text document support; no line deduplication',
              'reading_method':'local context observation checked against retained sense rules; trusted sources or valid lexical components on rejection; original GPT token boundaries retained',
              'companies':'unigram-only; no adjacent or bridging edges; deferred when over length or unencodable',
              'omissions':'all name/wordplay spans omitted; no adjacent bridge or artificial BOS/EOS',
              'excluded_spans':stats.excluded_spans}
    common=write_tables(output,stats,metadata)
    imported=load_tables(output/'unigram.tsv',output/'bigram.tsv',maximum)
    report_root.mkdir(parents=True,exist_ok=False)
    fields=['word','reason','company','count','documents','details']
    with (report_root/'deferred.tsv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fields,delimiter='\t',lineterminator='\n');writer.writeheader()
        for (word,reason,co),count in sorted(stats.deferred.items()):
            details=('length='+str(len(word))+'; limit='+str(maximum)) if reason=='over-length-limit' else 'unavailable='+''.join(sorted({c for c in word if c not in lex.words}))
            writer.writerow(dict(zip(fields,[word,reason,int(co),count,len(stats.deferred_docs[word,reason,co]),details])))
    summary={**common,'unigram_rows':len(imported.unigram_rows),'bigram_rows':len(imported.bigram_rows),
             'unigram_observations':sum(stats.unigrams.values()),'bigram_observations':sum(stats.pairs.values()),
             'company_observations':stats.company_observations,'company_ready':company_ready,'company_deferred':company_deferred,
             'reading_repairs':sum(r['after'] is not None for r in stats.reading_audit),'reading_rejections':sum(r['after'] is None for r in stats.reading_audit),
             'reading_audit':stats.reading_audit,
             'deferred_word_entries':len(stats.deferred),'deferred_observations':sum(stats.deferred.values()),
             'deferred_by_reason':dict(deferred_reasons(stats.deferred)), 'suppressed_bigram_observations':dict(stats.suppressed),
             'verification':{'committed_articles_unchanged':1500,'annotation_hashes':1500,'holdout_20_character_overlaps':0,
                             'round_trip_reader':True,'company_observations_accounted_for':True},
             'output_files':{k:{'path':str(output/(k+'.tsv')),'sha256':digest(output/(k+'.tsv'))} for k in ('unigram','bigram')}}
    (report_root/'report.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:summary[k] for k in ('unigram_rows','bigram_rows','unigram_observations','bigram_observations','excluded_spans','company_observations','company_ready','company_deferred','verification')},ensure_ascii=False,indent=2))
    return summary


def deferred_reasons(deferred):
    from collections import Counter
    result=Counter()
    for (_,reason,company),n in deferred.items():result[('company:' if company else 'ordinary:')+reason]+=n
    return result
