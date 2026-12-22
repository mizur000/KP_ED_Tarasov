"""Local-only web application. Python 3.10+, no third-party packages."""
import argparse, csv, io, json, sqlite3, webbrowser, threading
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from engine import SCHEMA, DEMO_DATE, demo, audit, parse_csv, validate_bundle, export_issues

ROOT=Path(__file__).resolve().parent
DB=ROOT/'warehouse.sqlite3'
MAX_BODY=12*1024*1024

@contextmanager
def connect():
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c: yield c
    finally: c.close()

def init():
    with connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, label TEXT NOT NULL, created_at TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS audits (id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), created_at TEXT NOT NULL, result TEXT NOT NULL)')
        for t,cols in SCHEMA.items():
            c.execute(f'CREATE TABLE IF NOT EXISTS {t} (snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), row_num INTEGER NOT NULL, '+','.join(f'{col} TEXT NOT NULL' for col in cols)+', PRIMARY KEY(snapshot_id,row_num))')
        c.execute('CREATE INDEX IF NOT EXISTS audits_snapshot ON audits(snapshot_id)')
        if not c.execute('SELECT 1 FROM snapshots LIMIT 1').fetchone():
            save(c,demo(True),'Демо: исходное',DEMO_DATE,30)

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

def history(c):
    rows=c.execute('SELECT a.id,a.snapshot_id,a.created_at,a.result,s.label FROM audits a JOIN snapshots s ON a.snapshot_id=s.id ORDER BY a.id DESC LIMIT 100')
    items = []
    for row in rows:
        result = json.loads(row['result'])
        entry = {key: row[key] for key in ('id', 'snapshot_id', 'created_at', 'label')}
        entry.update({key: result[key] for key in ('score', 'status', 'as_of', 'freshness', 'critical', 'affected')})
        entry['issue_count'] = len(result['issues'])
        items.append(entry)
    return items

class Handler(BaseHTTPRequestHandler):
    def send_data(self,data,typ='application/json; charset=utf-8',status=200,name=None):
        if not isinstance(data,(bytes,bytearray)):
            data=(json.dumps(data,ensure_ascii=False) if typ.startswith('application/json') else data).encode('utf-8')
        self.send_response(status); self.send_header('Content-Type',typ); self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        if name: self.send_header('Content-Disposition',f'attachment; filename="{name}"')
        self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        p=urlparse(self.path); args=parse_qs(p.query)
        try:
            if p.path=='/': return self.send_data((ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
            if p.path in ('/fonts/IBMPlexSans_700Bold.ttf', '/fonts/IBMPlexSans_400Regular.ttf', '/fonts/Manrope_700Bold.ttf'):
                return self.send_data((ROOT / p.path[1:]).read_bytes(), 'font/ttf')
            if p.path=='/api/schema': return self.send_data(SCHEMA)
            with connect() as c:
                rid=int(args['id'][0]) if 'id' in args else None
                if p.path=='/api/audit': return self.send_data(get_audit(c,rid))
                if p.path=='/api/history': return self.send_data(history(c))
                if p.path=='/api/export': return self.send_data(export_issues(get_audit(c,rid)),'text/csv; charset=utf-8',name='violations.csv')
                if p.path=='/api/report': return self.send_data(get_audit(c,rid),name='audit.json')
                if p.path=='/api/sample':
                    t=args.get('table',[''])[0]
                    if t not in SCHEMA: raise ValueError('Неизвестная таблица.')
                    s=io.StringIO(); w=csv.DictWriter(s,fieldnames=SCHEMA[t]); w.writeheader(); w.writerows(demo(True)[t]); return self.send_data('\ufeff'+s.getvalue(),'text/csv; charset=utf-8',name=t+'.csv')
            self.send_data({'error':'Не найдено'},status=404)
        except (ValueError,KeyError) as e: self.send_data({'error':str(e)},status=400)
    def do_POST(self):
        try:
            if self.headers.get('Origin') not in (None, f'http://{self.headers.get("Host")}'):
                raise ValueError('Запрос с другого источника запрещён.')
            if self.headers.get_content_type()!='application/json': raise ValueError('Ожидается JSON.')
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=MAX_BODY: raise ValueError('Размер запроса должен быть до 12 МБ.')
            d=json.loads(self.rfile.read(n)); dt=d.get('as_of',DEMO_DATE); fresh=d.get('freshness',30)
            with connect() as c:
                if self.path=='/api/demo':
                    dirty=d.get('dirty',True)
                    r=save(c,demo(dirty),'Демо: исходное' if dirty else 'Демо: эталонное',dt,fresh)
                elif self.path=='/api/import':
                    files=d.get('files',{}); b={t:parse_csv(files[t],t) for t in SCHEMA}; label=str(d.get('label','CSV импорт')).strip()[:100] or 'CSV импорт'
                    r=save(c,b,label,dt,fresh)
                elif self.path=='/api/rerun':
                    old=get_audit(c,int(d['id'])); sid=old['snapshot_id']; r=save_audit(c,sid,audit(get_bundle(c,sid),dt,fresh),old['label'])
                else: return self.send_data({'error':'Не найдено'},status=404)
            self.send_data(r)
        except (ValueError,KeyError,TypeError,AttributeError,csv.Error) as e: self.send_data({'error':str(e)},status=400)
        except sqlite3.Error: self.send_data({'error':'Ошибка базы данных. Повторите операцию.'},status=500)

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--port',type=int,default=8765); p.add_argument('--no-browser',action='store_true'); a=p.parse_args()
    init(); server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler); url=f'http://127.0.0.1:{a.port}'
    print('Insurance DQ | '+url+' | Ctrl+C для остановки',flush=True)
    if not a.no_browser: threading.Timer(.5,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
