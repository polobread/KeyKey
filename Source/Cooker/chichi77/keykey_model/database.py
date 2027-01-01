"""Explicit read-only inputs and isolated SQLite materialization (MIT)."""
from contextlib import contextmanager
import hashlib,json,math,shutil,sqlite3
from pathlib import Path
from .logging import digest

@contextmanager
def connect(path,log=None,write=False):
    path=Path(path).resolve()
    if log:log.path('WRITE' if write else 'READ',path)
    db=sqlite3.connect(path if write else path.as_uri()+'?mode=ro&immutable=1',uri=not write)
    try:
        if not write:db.execute('PRAGMA query_only=ON')
        else:
            db.execute('PRAGMA journal_mode=MEMORY');db.execute('PRAGMA temp_store=MEMORY')
        yield db
        if write:db.commit()
    except BaseException:
        if write:db.rollback()
        raise
    finally:db.close()

def fingerprint(path,omit_bigrams=frozenset()):
    def encoded(row):
        return (json.dumps([{'real':v.hex()} if isinstance(v,float) else {'blob':v.hex()} if isinstance(v,bytes) else v for v in row],ensure_ascii=False,separators=(',',':'))+'\n').encode()
    with connect(path) as db:
        schema=db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name').fetchall()
        tables={}
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            h=hashlib.sha256();count=0
            for row in db.execute('SELECT rowid,* FROM "'+name.replace('"','""')+'" ORDER BY rowid'):
                if name=='bigrams' and row[0] in omit_bigrams:continue
                h.update(encoded(row));count+=1
            tables[name]={'rows':count,'sha256':h.hexdigest()}
    return {'schema':hashlib.sha256(encoded(schema)).hexdigest(),'tables':tables}

def copy_database(source,target,log):
    target=Path(target)
    if target.exists():raise FileExistsError(target)
    log.path('READ',source);log.path('CREATE',target)
    shutil.copyfile(source,target)
    return target

def validate(path,log):
    with connect(path,log) as db:
        if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('SQLite integrity failure')
        for table,cols in [('unigrams',['qstring','current','probability','backoff']),('bigrams',['qstring','previous','current','probability'])]:
            if [r[1] for r in db.execute('PRAGMA table_info('+table+')')]!=cols:raise ValueError('Invalid schema: '+table)
        u={}
        for q,w,p,b in db.execute('SELECT * FROM unigrams'):
            if (q,w) in u or not all(math.isfinite(x) for x in (p,b)):raise ValueError('Duplicate or invalid Unigram')
            u[q,w]=p,b
        count=0
        for q,a,b,p in db.execute('SELECT * FROM bigrams'):
            parts=q.split(' ')
            if len(parts)!=2 or (parts[0],a) not in u or (parts[1],b) not in u or not math.isfinite(p):raise ValueError(f'Invalid Bigram endpoint: {q}/{a}/{b}')
            count+=1
    return {'unigrams':len(u),'bigrams':count,'sha256':digest(path),'bytes':Path(path).stat().st_size}
