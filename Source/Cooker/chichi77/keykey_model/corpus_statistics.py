"""Portable counted corpus evidence; company observations never create edges (MIT)."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import csv, io, json, math, re
from .corpus import HAN, MARKER, cut_tokens
from .names import name_marker_parts
from .readings import reading

U_FIELDS = ['qstring', 'word', 'reading', 'count', 'documents', 'word_documents',
            'ordinary_count', 'ordinary_documents', 'ordinary_word_documents',
            'unigram_only_count', 'unigram_only_documents', 'unigram_only_word_documents']
B_FIELDS = ['qstring', 'previous', 'current', 'count', 'documents', 'pair_documents']
PREFIX = '# chichi77-corpus-statistics\t'
SOURCE_POLICY_VERSION = 2
SOURCE_RULE_NAMES = ('numbers','geography','unigram','training_readings')


def source_policy_identity():
    """Bind source statistics to the actual parser/resolver implementation."""
    names=('corpus.py','corpus_statistics.py','reading_policy.py','reading_paths.py',
           'source_training.py','training_vocabulary.py')
    return {name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in names}


def source_rule_identity(paths):
    return {key:sha256(Path(paths[key]).read_bytes()).hexdigest() for key in SOURCE_RULE_NAMES}


def sound(query):
    return ' '.join(reading(query[i:i+2]) for i in range(0, len(query), 2))


def source_positions(source, cut):
    name_marker_parts(cut, 'counted source')
    positions = []; at = 0
    for index, char in enumerate(cut):
        if char in '〖〗⟦⟧':
            continue
        if at < len(source) and char == source[at]:
            positions.append(index); at += 1
        elif char != ' ':
            raise ValueError('Cut changed original characters at '+str(at))
    if at != len(source):
        raise ValueError('Cut truncated original characters')
    return positions


def cut_events(source, cut, companies):
    """Yield existing GPT word runs or one complete company; never infer boundaries."""
    positions = source_positions(source, cut)
    intervals = [(m.start(), m.end(), None) for m in MARKER.finditer(cut)]
    exclusions = len(intervals)
    for item in companies:
        start, end, text = item['start'], item['end'], item['text']
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source)
                or source[start:end] != text):
            raise ValueError('Invalid company source offsets')
        left, right = positions[start], positions[end-1]+1
        if (cut[left:right] != text or (left and cut[left-1].isalnum())
                or (right < len(cut) and cut[right].isalnum())):
            raise ValueError('Company is not a complete original token')
        intervals.append((left, right, text))
    intervals.sort(); previous = 0
    for left, right, _ in intervals:
        if left < previous:
            raise ValueError('Overlapping omission/company intervals')
        previous = right
    words = []; starts = True; result = []
    def seal(ends):
        nonlocal words
        if words:
            result.append(('run', words, starts, ends)); words = []
    def fragment(text):
        nonlocal starts
        for kind,token in cut_tokens(text):
            if kind=='word':words.append(token)
            elif kind=='boundary':seal(True);starts=True
    cursor = 0
    for left, right, company in intervals:
        fragment(cut[cursor:left]); seal(False); starts = False
        if company is not None:
            result.append(('company', [company], False, False))
        cursor = right
    fragment(cut[cursor:]); seal(True)
    return result, exclusions


@dataclass
class Statistics:
    unigrams: Counter = field(default_factory=Counter)
    ordinary: Counter = field(default_factory=Counter)
    companies: Counter = field(default_factory=Counter)
    pairs: Counter = field(default_factory=Counter)
    docs: dict = field(default_factory=lambda: defaultdict(set))
    ordinary_docs: dict = field(default_factory=lambda: defaultdict(set))
    company_docs: dict = field(default_factory=lambda: defaultdict(set))
    word_docs: dict = field(default_factory=lambda: defaultdict(set))
    ordinary_word_docs: dict = field(default_factory=lambda: defaultdict(set))
    company_word_docs: dict = field(default_factory=lambda: defaultdict(set))
    pair_docs: dict = field(default_factory=lambda: defaultdict(set))
    text_pair_docs: dict = field(default_factory=lambda: defaultdict(set))
    deferred: Counter = field(default_factory=Counter)
    deferred_docs: dict = field(default_factory=lambda: defaultdict(set))
    suppressed: Counter = field(default_factory=Counter)
    excluded_spans: int = 0
    company_observations: int = 0
    reading_audit: list = field(default_factory=list)

    def word(self, q, word, document, company=False):
        key = q, word
        self.unigrams[key] += 1; self.docs[key].add(document); self.word_docs[word].add(document)
        counter, docs, words = ((self.companies, self.company_docs, self.company_word_docs)
                                if company else (self.ordinary, self.ordinary_docs, self.ordinary_word_docs))
        counter[key] += 1; docs[key].add(document); words[word].add(document)

    def defer(self, word, reason, company, document):
        key = word, reason, company
        self.deferred[key] += 1; self.deferred_docs[key].add(document)

    def unigram_rows(self):
        for (q, w), n in sorted(self.unigrams.items()):
            k = q, w
            yield dict(zip(U_FIELDS, [q, w, sound(q), n, len(self.docs[k]), len(self.word_docs[w]),
                self.ordinary[k], len(self.ordinary_docs[k]), len(self.ordinary_word_docs[w]),
                self.companies[k], len(self.company_docs[k]), len(self.company_word_docs[w])]))

    def bigram_rows(self):
        for (qa, a, qb, b), n in sorted(self.pairs.items()):
            k = qa, a, qb, b
            yield dict(zip(B_FIELDS, [qa+' '+qb, a, b, n, len(self.pair_docs[k]), len(self.text_pair_docs[a,b])]))


def train_records(records, reviews, lexicon, maximum, numbers, geographic, reading_resolver=None):
    result = Statistics(); ids = set()
    def eligible(word):
        if not HAN.fullmatch(word):return 'non-Han-or-masked'
        if len(word) > maximum:return 'over-length-limit'
        if any(c not in lexicon.words for c in word):return 'unencodable-character'
        return None
    def count_run(words, starts, ends, document):
        if not words:return
        joined = ''.join(words)
        query = ''.join(t['query'] for t in lexicon.segment(joined))
        if len(query) != 2*len(joined):raise ValueError('Reading projection differs')
        tokens = []; at = 0;begin=starts
        def emit(ends):
            if not tokens:return
            edges=[]
            if begin:edges.append((('!', ''),tokens[0]))
            edges.extend(zip(tokens,tokens[1:]))
            if ends:edges.append((tokens[-1],('$','')))
            for (qa,a),(qb,b) in edges:
                if any(geographic(w) for w in (a,b) if w):
                    result.suppressed['geography']+=1
                elif numbers.joins(a,b) or numbers.other(a,b):
                    result.suppressed['number-unit']+=1
                else:
                    key=qa,a,qb,b
                    result.pairs[key]+=1;result.pair_docs[key].add(document);result.text_pair_docs[a,b].add(document)
        for word in words:
            preferred=query[at:at+2*len(word)];at+=2*len(word)
            q,method,parts=(reading_resolver.resolve(word,preferred) if reading_resolver else (preferred,'context-observation',()))
            if q!=preferred:
                result.reading_audit.append({'document':document,'word':word,'before':preferred,'after':q,'method':method,'components':parts})
            if q is None:
                emit(False);tokens=[];begin=False
                result.defer(word,'unresolved-sense-checked-reading',False,document)
            else:
                sound(q);result.word(q,word,document);tokens.append((q,word))
        emit(ends)
    for record in records:
        identifier = record['id']
        if identifier in ids:raise ValueError('Duplicate source article ID')
        ids.add(identifier)
        events, omitted = cut_events(record['text'], record['cut'], reviews[identifier]['unigram_only'])
        result.excluded_spans += omitted
        for kind, words, starts, ends in events:
            if kind == 'company':
                word = words[0]; result.company_observations += 1; reason = eligible(word)
                if reason:result.defer(word, reason, True, identifier)
                else:
                    preferred=''.join(t['query'] for t in lexicon.segment(word))
                    q,method,parts=(reading_resolver.resolve(word,preferred) if reading_resolver else (preferred,'context-observation',()))
                    if q!=preferred:
                        result.reading_audit.append({'document':identifier,'word':word,'before':preferred,'after':q,'method':method,'components':parts,'company':True})
                    if q is None:result.defer(word,'unresolved-sense-checked-reading',True,identifier)
                    else:
                        sound(q);result.word(q,word,identifier,company=True)
                continue
            chunk = []; begin = starts
            for word in words:
                reason = eligible(word)
                if reason:
                    count_run(chunk, begin, False, identifier); chunk = []; begin = False
                    result.defer(word, reason, False, identifier)
                else:chunk.append(word)
            count_run(chunk, begin, ends, identifier)
    return result


def table_bytes(fields, rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fields, delimiter='\t', lineterminator='\n')
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def write_tables(directory, stats, metadata):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=False)
    payloads = {'unigram':table_bytes(U_FIELDS, stats.unigram_rows()),
                'bigram':table_bytes(B_FIELDS, stats.bigram_rows())}
    common = {**metadata, 'schema':1, 'payload_sha256':{k:sha256(v).hexdigest() for k,v in payloads.items()}}
    header = (PREFIX+json.dumps(common, ensure_ascii=False, sort_keys=True, separators=(',',':'))+'\n').encode()
    for name, payload in payloads.items():(directory/(name+'.tsv')).write_bytes(header+payload)
    return common


def read_table(path, kind):
    raw = Path(path).read_bytes(); first, payload = raw.split(b'\n',1)
    text = first.decode('utf-8')
    if not text.startswith(PREFIX):raise ValueError('Missing corpus statistics metadata: '+str(path))
    meta = json.loads(text[len(PREFIX):])
    if meta.get('schema') != 1 or sha256(payload).hexdigest() != meta['payload_sha256'][kind]:
        raise ValueError('Corpus statistics payload identity differs')
    reader = csv.DictReader(io.StringIO(payload.decode('utf-8'), newline=''), delimiter='\t')
    if reader.fieldnames != (U_FIELDS if kind=='unigram' else B_FIELDS):raise ValueError('Invalid corpus statistics columns')
    rows = list(reader)
    for row in rows:
        integer_fields = U_FIELDS[3:] if kind=='unigram' else B_FIELDS[3:]
        for name in integer_fields:
            value = row[name]
            if not value.isdecimal():raise ValueError('Invalid corpus count: '+name)
            row[name] = int(value)
        if not 1 <= row['documents'] <= row['count'] or row['documents'] > meta['articles']:
            raise ValueError('Invalid corpus document support')
    return meta, rows


@dataclass
class ImportedStatistics:
    metadata: dict
    unigram_rows: list
    bigram_rows: list
    ordinary_counts: Counter = field(default_factory=Counter)
    ordinary_documents: dict = field(default_factory=dict)
    ordinary_readings: dict = field(default_factory=lambda: defaultdict(set))
    text_pairs: Counter = field(default_factory=Counter)
    pair_documents: dict = field(default_factory=dict)
    reading_pairs: dict = field(default_factory=lambda: defaultdict(set))


def load_tables(unigram, bigram, maximum=7):
    um, ur = read_table(unigram,'unigram'); bm, br = read_table(bigram,'bigram')
    if um != bm:raise ValueError('Mismatched corpus statistics bundle')
    result = ImportedStatistics(um,ur,br); keys = set(); words = {}
    for row in ur:
        q,w = row['qstring'],row['word']; k = q,w
        if k in keys or not HAN.fullmatch(w) or not 1 <= len(w) <= maximum or len(q)!=2*len(w) or sound(q)!=row['reading']:
            raise ValueError('Invalid or duplicate counted unigram')
        keys.add(k)
        if row['ordinary_count']+row['unigram_only_count'] != row['count']:
            raise ValueError('Unigram category counts differ')
        for prefix in ('ordinary','unigram_only'):
            n,d,wd = (row[prefix+s] for s in ('_count','_documents','_word_documents'))
            if not 0 <= d <= n or (n==0)!=(d==0) or not d <= wd <= um['articles']:
                raise ValueError('Invalid categorized document support')
        if not row['documents'] <= row['word_documents'] <= um['articles']:
            raise ValueError('Invalid word document support')
        consistency=tuple(row[n] for n in ('word_documents','ordinary_word_documents','unigram_only_word_documents'))
        if w in words and words[w]!=consistency:raise ValueError('Word support differs between readings')
        words[w]=consistency
        if row['ordinary_count']:
            result.ordinary_counts[w]+=row['ordinary_count']
            result.ordinary_documents[w]=row['ordinary_word_documents']; result.ordinary_readings[w].add(q)
    pairs=set()
    for row in br:
        query,a,b = row['qstring'],row['previous'],row['current']
        parts=query.split(' ')
        if len(parts)!=2:raise ValueError('Invalid Bigram reading pair')
        qa,qb=parts;k=qa,a,qb,b
        if k in pairs or not (a or b):raise ValueError('Invalid or duplicate counted Bigram')
        pairs.add(k)
        for q,w,sentinel in ((qa,a,'!'),(qb,b,'$')):
            if (w and (q,w) not in keys) or (not w and q!=sentinel):raise ValueError('Missing counted Bigram endpoint')
            if w and q not in result.ordinary_readings[w]:raise ValueError('Company-only unigram used in Bigram')
        if not row['documents']<=row['pair_documents']<=um['articles']:raise ValueError('Invalid pair support')
        if (a,b) in result.pair_documents and result.pair_documents[a,b]!=row['pair_documents']:
            raise ValueError('Pair support differs between readings')
        result.text_pairs[a,b]+=row['count']; result.pair_documents[a,b]=row['pair_documents'];result.reading_pairs[a,b].add((qa,qb))
    return result


def configured(env):
    config=env.config.get('corpus_statistics')
    if not config:return None
    if hasattr(env,'source_statistics'):return env.source_statistics
    result=load_tables(env.path(config['unigram']),env.path(config['bigram']),env.rules['unigram']['maximum_phrase_characters'])
    if result.metadata.get('source_policy_version')!=SOURCE_POLICY_VERSION:
        raise ValueError('Counted corpus token/reading policy changed; retrain source')
    if result.metadata.get('source_policy_sha256')!=source_policy_identity():
        raise ValueError('Counted corpus source implementation changed; retrain source')
    from .source_training import validation_identity, raw_reading_identity, trusted_reading_identity
    if any(item.get('id')==result.metadata['source_id'] for item in env.config.get('training_sources',[])):
        raise ValueError('Counted corpus source ID duplicates a training source')
    if 'rule_sha256' in result.metadata:
        actual=source_rule_identity(env.rule_paths)
        if result.metadata['rule_sha256']!=actual:raise ValueError('Counted corpus rules changed; retrain source')
    if 'raw_reading_source_sha256' in result.metadata and result.metadata['raw_reading_source_sha256']!=raw_reading_identity(env.config):
        raise ValueError('Counted corpus raw reading sources changed; retrain source')
    if ('trusted_reading_sources_sha256' in result.metadata and
            result.metadata['trusted_reading_sources_sha256']!=trusted_reading_identity(env.config)):
        raise ValueError('Counted corpus trusted reading sources changed; retrain source')
    identity,_=validation_identity(env.config.get('validation',{}),env.resolve_string)
    if result.metadata['validation_identity']!=identity:raise ValueError('Counted corpus holdout identity changed; retrain source')
    env.source_statistics=result
    return result


def add_company_unigrams(env):
    """Add only new complete company keys after all Bigram generation/pruning."""
    stats=configured(env)
    if stats is None:return {'added':0}
    from .database import connect
    policy=env.rules['unigram']['training']; total=env.unigram_total_count
    target=env.stage_file('company-unigrams.db');env.copy_current(target);audit=[]
    with connect(target,env.log,write=True) as db:
        before=db.execute('SELECT rowid,* FROM bigrams ORDER BY rowid').fetchall()
        for row in stats.unigram_rows:
            if not row['unigram_only_count']:continue
            q,w=row['qstring'],row['word']
            if db.execute('SELECT 1 FROM unigrams WHERE qstring=? AND current=?',(q,w)).fetchone():continue
            count=min(policy['maximum_equivalent_count'],max(policy['minimum_equivalent_count'],row['unigram_only_word_documents']**policy['document_exponent']))
            p=math.log10(count/total);peer=db.execute('SELECT MAX(probability) FROM unigrams WHERE qstring=?',(q,)).fetchone()[0]
            if peer is not None:p=min(p,peer-policy['homophone_gap'])
            db.execute('INSERT INTO unigrams VALUES(?,?,?,0)',(q,w,p));audit.append({'word':w,'qstring':q,'probability':p,'source_count':row['unigram_only_count']})
        if before!=db.execute('SELECT rowid,* FROM bigrams ORDER BY rowid').fetchall():raise ValueError('Company stage changed Bigram rows')
    env.current=target;env.write_json('sources/company-unigrams.json',audit)
    return {'added':len(audit),'bigram_rows_unchanged':True}
