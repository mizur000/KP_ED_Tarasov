"""Логические объёмы измеряются в байтах исходных файлов, без накладных расходов БД."""
from collections import Counter,defaultdict
from datetime import datetime,timezone,timedelta
from pathlib import PurePosixPath
import json,re,math,zlib,io,csv
from warehouse import now
from store import digest

CATEGORIES=['Рабочие','Отчёты','Резервные','Производные']
DEFAULT=dict(days=90,price=3.0,energy=0.15,budget=100,retention=dict(zip(CATEGORIES,[730,365,180,120])))

def config(c):
    row=c.execute('SELECT config FROM settings WHERE id=1').fetchone()
    return json.loads(row[0]) if row else DEFAULT

def configure(c,d):
    vals={}
    for k in ['days','price','energy','budget']:
        n=float(d[k])
        if not math.isfinite(n) or not 0<n<=1000000 or (k=='days' and not n.is_integer()):
            raise ValueError('Параметры должны быть положительными, до 1 000 000. Срок задаётся целыми днями.')
        vals[k]=n
    vals['retention']={k:int(d['retention'][k]) for k in CATEGORIES}
    if not all(1<=n<=36500 for n in vals['retention'].values()):
        raise ValueError('Срок хранения от 1 до 36 500 дней.')
    c.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(json.dumps(vals),))

def text(v,limit=120):
    if not isinstance(v,str) or not v.strip() or len(v)>limit or any(ord(x)<32 for x in v):
        raise ValueError(f'Заполните текстовые поля (не более {limit} символов).')
    return v.strip()

def dt(s):
    v=datetime.fromisoformat(s.replace('Z','+00:00'))
    if not v.tzinfo:raise ValueError('Укажите дату с часовым поясом.')
    return v.astimezone(timezone.utc)

def add(c,name,data,owner,category='Рабочие',dept='Страхование',modified=None,created=None,accessed=None):
    name=text(name,300)
    if category not in CATEGORIES: raise ValueError('Неизвестная категория.')
    if len(data)>8*1024**2:raise ValueError('Один объект не должен превышать 8 МиБ.')
    if c.execute('SELECT coalesce(sum(size),0) FROM objects').fetchone()[0]+len(data)>128*1024**2:
        raise ValueError('Учебный каталог ограничен 128 МиБ.')
    modified=dt(modified or now()).isoformat(timespec='seconds')
    born=created or now()
    kind=PurePosixPath(name).suffix[1:].lower()[:20] or 'без типа'
    return c.execute("""INSERT INTO objects(name,kind,category,dept,owner,created,modified,accessed,sha,size,packed,content,state,request)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(name,kind,category,text(dept),owner,born,modified,accessed or now(),
        digest(data),len(data),len(zlib.compress(data)),data,'active','')).lastrowid

def sample(c,b,owner):
    def past(n):return (datetime.now(timezone.utc)-timedelta(days=n)).isoformat(timespec='seconds')
    for t,rows in b.items():
        s=io.StringIO()
        w=csv.DictWriter(s,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
        data=s.getvalue().encode()
        dept='Выплаты' if t in ('claims','ledger') else 'Продажи'
        add(c,t+'.csv',data,owner,dept=dept,created=past(50),modified=past(8))
        if t=='clients':
            add(c,'clients_copy.csv',data,owner,'Резервные',dept,past(165),past(165),past(150))
        if t=='claims':
            add(c,'claims_v1.csv',data[:data.rfind(b'\n',0,-2)+1],owner,'Производные',dept,past(160),past(160),past(145))
        if t=='policies':
            add(c,'policies_v1.csv',data[:data.rfind(b'\n',0,-2)+1],owner,'Отчёты',dept,past(130),past(135),past(122))
    add(c,'summary.txt','Учебный отчёт о выплатах'.encode(),owner,'Отчёты','Выплаты',past(30),past(30),past(22))

def rows(c,owner=None):
    conf=config(c);today=datetime.now(timezone.utc)
    q='SELECT id,name,kind,category,dept,owner,created,modified,accessed,sha,size,packed,state,request,confirmed FROM objects'
    items=[dict(x) for x in c.execute(q+(' WHERE owner=?' if owner else '')+' ORDER BY id',(owner,) if owner else ())]
    versions=defaultdict(list)
    for x in items:
        x['age']=max(0,(today-dt(x['created'])).days)
        x['idle']=max(0,(today-dt(x['accessed'])).days)
        x['dark']=x['idle']>=conf['days']
        x['expired']=x['age']>=conf['retention'][x['category']]
        x['family']=re.sub(r'([_ .-](v|ver|версия)[_ .-]?\d+|[_ -]copy)(?=\.[^.]+$)','',PurePosixPath(x['name']).name.lower())
        versions[(x['owner'],x['family'])].append(x)
    for group in versions.values():
        for x in group:
            x['version']=len({o['sha'] for o in group})>1
    seen={}
    for x in sorted(items,key=lambda o:(o['state']!='active',o['category']!='Рабочие',o['dark'],o['id'])):
        x['duplicate']=seen.get(x['sha'])
        seen.setdefault(x['sha'],x['id'])
        if not x['duplicate']:x['confirmed']=0
        x['candidate']=bool(x['duplicate'] or x['expired'] or x['dark'])
    return items

def archive_due(c):
    ids=[(x['id'],) for x in rows(c) if x['state']=='active' and x['expired']]
    c.executemany("UPDATE objects SET state='archive',request=CASE WHEN request='archive' THEN '' ELSE request END WHERE id=?",ids)
    return [i[0] for i in ids]

def metrics(c,quality,owner=None):
    opts=config(c)
    files=rows(c,owner)
    def cost(n):
        return {'size':n,'rub':n/1e9*opts['price'],'kwh':n/1e9*opts['energy']}
    def amount(group):return sum(x['size'] for x in group)
    total=amount(files)
    dup=[x for x in files if x['duplicate']]
    dark=[x for x in files if x['dark']]
    exp=[x for x in files if x['expired']]
    candidates=[x for x in files if x['candidate']]
    def groups(k):
        a=Counter()
        for x in files:a[x[k]]+=x['size']
        return dict(a)
    def fraction(n):return 100*n/total if total else 0
    q=quality['score']
    def scores(items):
        size=amount(items)
        if not items or not size or q is None:return None,None
        duplicated=size-sum({x['sha']:x['size'] for x in items}.values())
        volume=100*min(1,opts['budget']*1e6/size)
        redundancy=100*(1-duplicated/size)
        freshness=100*(1-amount(x for x in items if x['dark'] or x['expired'])/size)
        score=.15*volume+.25*redundancy+.20*freshness+.40*q
        return score,[volume,redundancy,freshness,q]
    score,parts=scores(files)
    projected,_=scores([x for x in files if not x['duplicate']])
    def affected(ids):
        return len({(i['table'],i['row']) for i in quality['issues'] if i['rule'] in ids})
    denom=sum(quality['counts'][k] for k in ('clients','policies','claims'))
    def share(ids):return 100*affected(ids)/denom if denom else None
    age=[x['age'] for x in files]
    return dict(weights={'volume':.15,'redundancy':.25,'freshness':.20,'quality':.40},
        score=score,toxicity=100-score if score is not None else None,parts=parts,quality=q,run=quality['id'],projected=projected,
        objects=len(files),users=c.execute('SELECT count(*) FROM users').fetchone()[0],
        total=cost(total),duplicates=cost(amount(dup)),dark=cost(amount(dark)),expired=cost(amount(exp)),
        overlap=cost(amount(x for x in files if x['dark'] or x['duplicate'])),candidates=cost(amount(candidates)),
        ndup=len(dup),ndark=len(dark),nexpired=len(exp),versions=sum(x['version'] for x in files),
        avg=sum(age)/len(age) if age else 0,oldest=max(age,default=0),
        compression=total/sum(x['packed'] for x in files) if files else None,
        bytype=groups('kind'),bydept=groups('dept'),bycat=groups('category'),
        copies=fraction(sum(x['size'] for x in files if x['category'] in ('Резервные','Производные'))),
        missing=share(['R01','R02']),failed=100*quality['affected']/denom if denom else None,
        conflicts=share(['R07','R08','R11','R12']),invalid=share(['R05','R06','R12']),
        settings=opts,ts=now(),archived=sum(x['state']=='archive' for x in files))
