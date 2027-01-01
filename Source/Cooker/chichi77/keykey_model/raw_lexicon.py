"""Source counts/readings and unigram mass estimation; original MIT implementation."""
from collections import defaultdict
import csv,json,math
from pathlib import Path
from .readings import query_for_reading,reading
from .cin_sources import load_cin,load_counts,build_rows,FIELDS
from .database import connect,copy_database
from .logging import digest

def write_tsv(path,fields,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fields,delimiter='\t',lineterminator='\n',extrasaction='ignore')
        writer.writeheader();writer.writerows(rows)

class SourceLexicon:
    def __init__(self,policy):
        self.policy=policy;self.counts={};self.queries={};self.origins={};self.cin_counts={}
    def add(self,word,count,query,origin,override=False):
        if not math.isfinite(count) or count<=0:raise ValueError('Invalid raw count: '+word)
        if len(query)!=2*len(word):raise ValueError('Raw reading span differs: '+word)
        if word not in self.counts:self.counts[word]=count
        elif override:self.counts[word]=max(self.counts[word],count)
        self.queries.setdefault(word,{}).setdefault(query,origin)
        self.origins.setdefault(word,origin)
    def scores(self):
        total=sum(self.counts[w] for w in self.queries if self.queries[w])
        if not math.isfinite(total) or total<=0:raise ValueError('Empty source unigram mass')
        evidence=defaultdict(lambda:defaultdict(float))
        for word,queries in self.queries.items():
            if len(word)<2:continue
            per=self.counts[word]/len(queries)
            for query in queries:
                for i,ch in enumerate(word):evidence[ch][query[2*i:2*i+2]]+=per
        rows=[('*','',-99.0,0.0),('!','',0.0,0.0),('$','',0.0,0.0)]
        for word,queries in self.queries.items():
            own=self.counts[word];den=sum(evidence[word][q] for q in queries)
            confidence=min(own/(own+self.policy['reading_evidence_prior']),self.policy['maximum_reading_evidence_weight'])
            base=math.log10(own/total)
            for q in queries:
                if (word,q) in self.cin_counts:weight=self.cin_counts[word,q]/own
                elif len(word)==1 and len(queries)>1 and den:
                    weight=(1-confidence)/len(queries)+confidence*evidence[word][q]/den
                else:weight=1.0/len(queries)
                rows.append((q,word,base+math.log10(weight),0.0))
        return total,rows

def read_sources(env):
    cfg=env.config['raw_lexicon'];policy=env.rules['unigram'];model=SourceLexicon(policy)
    counts_path=env.path(cfg['counts']);mapping=env.path(cfg['mappings']);cin=env.path(cfg['cin'])
    all_counts=load_counts(counts_path);model.mcp_counts=all_counts
    counts={w:n for w,n in all_counts.items() if n>0 and 1<=len(w)<=policy['maximum_phrase_characters']}
    for number,line in enumerate(mapping.read_text().splitlines(),1):
        parts=line.split()
        if not parts or parts[0] not in counts or len(parts)-1!=len(parts[0]):continue
        word=parts[0];query=''.join(query_for_reading(s) for s in parts[1:])
        model.add(word,counts[word],query,{'file':str(mapping),'line':number,'kind':'mcp'})
    groups,by_character,duplicates=load_cin(cin)
    selectable={(entry.character,q) for q,entries in groups.items() for entry in entries}
    for query,entries in groups.items():
        for entry in entries:
            if entry.character in counts:
                model.add(entry.character,counts[entry.character],query,{'file':str(cin),'line':entry.line,'kind':'cin'})
    env.base_supplement_paths=[]
    skipped=[]
    for spec in cfg['supplements']:
        path=env.path(spec['path']);env.base_supplement_paths.append(path)
        for number,line in enumerate(path.read_text().splitlines(),1):
            fields=line.split('\t')
            if len(fields)<3 or not fields[1].replace('.','',1).isdigit():continue
            word,value,sound=fields[:3];syllables=sound.split();count=float(value)
            if not 1<=len(word)<=policy['maximum_phrase_characters'] or len(syllables)!=len(word) or count<=0:
                skipped.append({'file':str(path),'line':number,'word':word,'reason':'span/count'});continue
            try:query=''.join(query_for_reading(s) for s in syllables)
            except ValueError:
                skipped.append({'file':str(path),'line':number,'word':word,'reason':'unencodable'});continue
            if len(word)==1 and (word,query) not in selectable:
                skipped.append({'file':str(path),'line':number,'word':word,'reason':'single-reading-not-in-cin'});continue
            model.add(word,count,query,{'file':str(path),'line':number,'kind':'base-supplement'},override=spec.get('override_count',True))
    calibrated,targets=build_rows(groups,by_character,all_counts,policy['cin_ratio'])
    model.cin_counts={(r['character'],r['qstring']):float(r['target_count']) for r in calibrated}
    for row in calibrated:
        if row['qstring'] not in model.queries.get(row['character'],{}):raise ValueError('CIN calibration endpoint missing')
        if model.counts[row['character']]!=int(row['source_count']):raise ValueError('CIN source count changed')
    cin_output=env.output/'sources/cin-character-reading-frequencies.tsv'
    write_tsv(cin_output,FIELDS,calibrated)
    env.generated_reading_frequencies=cin_output;env.generated_reading_frequency_count=len(calibrated)
    env.raw_model=model;env.raw_selectable=selectable;env.raw_cin_groups=groups
    env.write_json('sources/cin-report.json',{'ratio':policy['cin_ratio'],'rows':len(calibrated),'targets':len(targets),'duplicates':duplicates,'inputs':{str(p):digest(p) for p in [counts_path,mapping,cin]}})
    env.write_json('sources/base-supplement-skipped.json',skipped)
    total,rows=model.scores()
    return {'source_words':len(model.queries),'bootstrap_rows':len(rows),'bootstrap_total_count':total,
            'generated_cin_rows':len(calibrated),'cin_frequency_table':str(cin_output)}

def replace_unigrams(target,rows,log):
    with connect(target,log,write=True) as db:
        db.execute('DELETE FROM bigrams');db.execute('DELETE FROM unigrams')
        db.executemany('INSERT INTO unigrams VALUES(?,?,?,?)',rows)

def generated_roster(env,path,label):
    import gzip,io
    output=env.output/'sources'/label
    with connect(path,env.log) as db,output.open('wb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as zipped,io.TextIOWrapper(zipped,encoding='utf-8',newline='') as stream:
        count=0
        for row in db.execute('SELECT * FROM unigrams ORDER BY rowid'):
            stream.write('\t'.join(map(str,row))+'\n');count+=1
    env.artifacts[label]=output
    return {'file':str(output),'rows':count,'sha256':digest(output)}
