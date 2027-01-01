"""Python reading expansion, capped evidence smoothing and backoff (MIT)."""
from collections import Counter,defaultdict
import json,math,re
from .database import connect
from .numbers import NumberRules
from .numeric_math import power10

def build(env):
    policy=env.config['bigram'];prior=policy['prior'];cap=policy['count_cap']
    if not isinstance(prior,(int,float)) or not math.isfinite(prior) or prior<=0 or not isinstance(cap,int) or cap<1:raise ValueError('Invalid Bigram prior or cap')
    pow10,backend=power10(policy.get('math_backend','pow'));env.log.emit('MATH '+backend)
    number=NumberRules(env.rules['numbers']);geo=env.rules['geography'];names=set(geo['names']);full=re.compile(geo['full_pattern']);suffix=re.compile(geo['suffix_pattern'])
    def geographic(w):return w in names or full.fullmatch(w) or (len(w)>=geo['minimum_suffix_length'] and suffix.search(w))
    excluded={tuple(x) for x in env.rules['numbers']['excluded_readings']};readings=defaultdict(list)
    with connect(env.current,env.log) as db:
        for q,w,p in db.execute("SELECT qstring,current,probability FROM unigrams WHERE current<>'' ORDER BY qstring,current"):
            if (q,w) not in excluded:readings[w].append((q,pow10(p)))
    masses={w:sum(m for q,m in values) for w,values in readings.items()};included=[];outgoing=Counter();suppressed=Counter()
    tokens=sum(n for (a,b),n in env.pairs.items() if b);ends=sum(n for (a,b),n in env.pairs.items() if a and not b)
    if not tokens or not ends:raise ValueError('Training must contain tokens and sentence ends')
    eos=ends/(tokens+ends)
    for (a,b),n in sorted(env.pairs.items()):
        if any(geographic(w) for w in (a,b) if w):suppressed['geography']+=1
        elif any(w not in readings for w in (a,b) if w):suppressed['missing_reading']+=1
        elif number.joins(a,b) or number.other(a,b):suppressed['number_unit']+=1
        else:
            capped=min(cap,n);included.append((a,b,capped));outgoing[a]+=capped
    target=env.stage_file('bigram.db');env.copy_current(target);count=0
    with connect(target,env.log,write=True) as db:
        db.execute('DELETE FROM bigrams')
        for index,(a,b,n) in enumerate(included,1):
            left=readings[a] if a else [('!',1.0)];right=readings[b] if b else [('$',eos)]
            denominator=outgoing[a]+prior;ratio=n/masses[b] if b else 0.0;final_count=0.0 if b else n
            for qb,mass in right:
                probability=math.log10((mass*ratio+prior*mass+final_count)/denominator)
                if not math.isfinite(probability):raise ValueError('Invalid Bigram score')
                for qa,_ in left:
                    db.execute('INSERT INTO bigrams VALUES(?,?,?,?)',(qa+' '+qb,a,b,probability));count+=1
            if index%25000==0:env.log.progress('expand reading pairs',index,len(included))
        db.execute("UPDATE unigrams SET backoff=0 WHERE current<>'' OR qstring='!'")
        db.executemany("UPDATE unigrams SET backoff=? WHERE current=? AND (current<>'' OR qstring='!')",((math.log10(prior/(prior+n)),w) for w,n in sorted(outgoing.items())))
    env.current=target
    return {'bigrams':count,'included_text_pairs':len(included),'suppressed':dict(suppressed),'eos_background':eos,'prior':prior,'count_cap':cap,'math_backend':backend}
