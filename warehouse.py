from engine import SCHEMA, audit, validate_bundle
import csv, io, json
from datetime import datetime, timezone

def init(c):
    c.execute('CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, label TEXT NOT NULL, created_at TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS audits (id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), created_at TEXT NOT NULL, result TEXT NOT NULL)')
    for t,cols in SCHEMA.items():
        c.execute(f'CREATE TABLE IF NOT EXISTS {t} (snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), row_num INTEGER NOT NULL, '+','.join(f'{col} TEXT NOT NULL' for col in cols)+', PRIMARY KEY(snapshot_id,row_num))')
    c.execute('CREATE INDEX IF NOT EXISTS audits_snapshot ON audits(snapshot_id)')


def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')

def save(c,b,label,as_of,freshness):
    b=validate_bundle(b); result=audit(b,as_of,freshness)
    sid=c.execute('INSERT INTO snapshots(label,created_at) VALUES (?,?)',(label,now())).lastrowid
    for t,cols in SCHEMA.items():
        c.executemany(f'INSERT INTO {t} VALUES ('+','.join('?' for _ in range(len(cols)+2))+')',[(sid,i,*[r[k] for k in cols]) for i,r in enumerate(b[t],1)])
    return save_audit(c,sid,result,label)

def save_audit(c,sid,result,label):
    ts=now(); rid=c.execute('INSERT INTO audits(snapshot_id,created_at,result) VALUES (?,?,?)',(sid,ts,json.dumps(result,ensure_ascii=False))).lastrowid
    return dict(result,id=rid,snapshot_id=sid,label=label,created_at=ts)

def get_audit(c,rid=None):
    q='SELECT a.*,s.label FROM audits a JOIN snapshots s ON a.snapshot_id=s.id '
    row=c.execute(q+('WHERE a.id=?' if rid is not None else 'ORDER BY a.id DESC LIMIT 1'),(rid,) if rid is not None else ()).fetchone()
    if not row: raise ValueError('Аудит не найден.')
    return dict(json.loads(row['result']),id=row['id'],snapshot_id=row['snapshot_id'],label=row['label'],created_at=row['created_at'])

def get_bundle(c,sid):
    return {t:[dict(r) for r in c.execute(f'SELECT {",".join(cols)} FROM {t} WHERE snapshot_id=? ORDER BY row_num',(sid,))] for t,cols in SCHEMA.items()}

def history(c,owner=None):
    rows=c.execute('SELECT a.id,a.snapshot_id,a.created_at,a.result,s.label FROM audits a JOIN snapshots s ON a.snapshot_id=s.id WHERE (? IS NULL OR a.snapshot_id IN (SELECT sid FROM owners WHERE login=?)) ORDER BY a.id DESC LIMIT 100',(owner,owner))
    items = []
    for row in rows:
        result = json.loads(row['result'])
        entry = {key: row[key] for key in ('id', 'snapshot_id', 'created_at', 'label')}
        entry.update({key: result[key] for key in ('score', 'status', 'as_of', 'freshness', 'critical', 'affected')})
        entry['issue_count'] = len(result['issues'])
        items.append(entry)
    return items

