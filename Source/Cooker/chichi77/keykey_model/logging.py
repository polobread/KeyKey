"""Console/file progress and audited Python filesystem operations (MIT)."""
from __future__ import annotations
import hashlib,json,os,sys,threading,time
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import unquote,urlsplit

def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

class RunLog:
    def __init__(self, output):
        self.output=Path(output).resolve();self.started=time.monotonic();self.stage='preflight'
        self.writable_roots={self.output}
        self.records={};self.guard=threading.local();self.lock=threading.RLock();self.active=True
        self.stream=(self.output/'run.log').open('x',encoding='utf-8')
        self.ledger=(self.output/'files.jsonl').open('x',encoding='utf-8')
        self.internal={self.output/'run.log',self.output/'files.jsonl'}
        self.emit(f'OUTPUT {self.output}')
        for path in sorted(self.internal):
            row={'operation':'CREATE','path':str(path),'stage':self.stage,'accesses':1}
            self.records['CREATE',str(path)]=row
            self.ledger.write(json.dumps(row,ensure_ascii=False)+'\n');self.emit('CREATE '+str(path))
        self.ledger.flush()
    @contextmanager
    def writable_scope(self,path):
        path=Path(path).resolve();present=path in self.writable_roots;self.writable_roots.add(path)
        try:yield
        finally:
            if not present:self.writable_roots.remove(path)
    def emit(self,message):
        with self.lock:
            line=f'[{time.monotonic()-self.started:8.1f}s] [{self.stage}] {message}'
            print(line,flush=True);self.stream.write(line+'\n');self.stream.flush()
    def progress(self,label,done,total):
        self.emit(f'{label}: {done:,}/{total:,} ({100*done/total:.1f}%)' if total else f'{label}: {done:,}')
    def path(self,operation,value):
        previous=getattr(self.guard,"busy",False);self.guard.busy=True
        try:return self._path(operation,value)
        finally:self.guard.busy=previous
    def _path(self,operation,value):
        if isinstance(value,int) or not isinstance(value,(str,bytes,os.PathLike)):return
        value=os.fsdecode(value)
        if value in (':memory:',''):return
        if value.startswith('file:'):value=unquote(urlsplit(value).path)
        path=Path(value).resolve()
        write=operation in ('CREATE','WRITE','DELETE','RENAME','MKDIR')
        if write and not any(path.is_relative_to(root) for root in self.writable_roots):
            raise PermissionError(f'Pipeline write outside isolated output: {path}')
        if path in self.internal:return
        key=operation,str(path)
        with self.lock:
            if key in self.records:
                self.records[key]['accesses']+=1;return
            row={'operation':operation,'path':str(path),'stage':self.stage,'accesses':1}
            if operation=='READ' and path.is_file() and not path.is_relative_to(self.output):
                row['input_sha256']=digest(path)
            self.records[key]=row
            self.ledger.write(json.dumps(row,ensure_ascii=False)+'\n');self.ledger.flush()
            self.emit(f'{operation} {path}')
    def audit(self,event,args):
        if not self.active or getattr(self.guard,'busy',False):return
        self.guard.busy=True
        try:
            if event=='open':
                path,mode,flags=args
                writing=(isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and bool(flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)))
                self.path('WRITE' if writing else 'READ',path)
            elif event=='sqlite3.connect':
                # SQLite is not intercepted by Python open; the stage must declare
                # read/write intent before connecting. Audit also records the path.
                value=os.fsdecode(args[0])
                path=Path(unquote(urlsplit(value).path) if value.startswith('file:') else value).resolve()
                if value!=':memory:' and not path.is_relative_to(self.output) and 'mode=ro' not in value:
                    raise PermissionError(f'SQLite writable input outside output: {path}')
                self.path('READ' if 'mode=ro' in value else 'WRITE',value)
            elif event in ('os.remove','os.rmdir'):self.path('DELETE',args[0])
            elif event in ('os.rename','os.replace'):
                self.path('RENAME',args[0]);self.path('RENAME',args[1])
            elif event=='os.mkdir':self.path('MKDIR',args[0])
            elif event=='subprocess.Popen':
                self.path('EXECUTE',args[0]);self.emit('COMMAND '+json.dumps(args[1],ensure_ascii=False))
        finally:self.guard.busy=False
    def install(self):
        sys.addaudithook(self.audit)
        for p in sorted(Path(__file__).parent.glob('*.py')):self.path('READ',p)
    def verify_inputs(self):
        checked={}
        for row in list(self.records.values()):
            if 'input_sha256' in row:
                path=Path(row['path']);actual=digest(path)
                if actual!=row['input_sha256']:raise ValueError(f'Input changed during run: {path}')
                checked[str(path)]=actual
        return checked
    def finish(self,status,details):
        inputs=self.verify_inputs()
        self.emit('STATUS '+status)
        manifest={'status':status,'elapsed_seconds':time.monotonic()-self.started,'details':details,
                  'protected_inputs':inputs,'files':list(self.records.values())}
        # This final report records all earlier accesses, including log/ledger
        # creation, without recursively recording its own JSON serialization.
        self.path('CREATE',self.output/'files.json');self.path('CREATE',self.output/'run.json')
        manifest['files']=list(self.records.values())
        (self.output/'files.json').write_text(json.dumps(manifest['files'],ensure_ascii=False,indent=2)+'\n')
        (self.output/'run.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        self.active=False;self.stream.close();self.ledger.close()
