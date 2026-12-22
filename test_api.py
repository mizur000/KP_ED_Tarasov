"""Integration tests use a temporary SQLite file and a local HTTP server."""
import csv, io, json, tempfile, threading, unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import app
from engine import SCHEMA,demo

class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.old=app.DB; app.DB=Path(cls.tmp.name)/'test.sqlite3'; app.init()
        cls.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler); cls.url=f'http://127.0.0.1:{cls.server.server_port}'; cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True); cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(); app.DB=cls.old; cls.tmp.cleanup()
    def get(self,path):
        with urlopen(self.url+path,timeout=10) as r: return r.read()
    def post(self,path,data):
        with urlopen(Request(self.url+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'}),timeout=10) as r: return json.load(r)
    def test_local_fonts(self):
        html = self.get('/').decode('utf-8')
        for font in ('Manrope_700Bold.ttf', 'IBMPlexSans_400Regular.ttf', 'IBMPlexSans_700Bold.ttf'):
            path = '/fonts/' + font
            self.assertIn(path, html)
            with urlopen(self.url + path, timeout=10) as response:
                self.assertEqual(response.headers.get_content_type(), 'font/ttf')
                self.assertEqual(response.read(), (app.ROOT / 'fonts' / font).read_bytes())

    def test_workflow(self):
        self.assertIn(b'Insurance DQ',self.get('/')); self.assertEqual(json.loads(self.get('/api/schema')),SCHEMA)
        dirty=json.loads(self.get('/api/audit')); self.assertEqual(len(dirty['issues']),185)
        self.assertIn('R11',self.get('/api/export?id='+str(dirty['id'])).decode('utf-8-sig'))
        self.assertEqual(json.loads(self.get('/api/report?id='+str(dirty['id'])))['score'],dirty['score'])
        clean=self.post('/api/demo',{'dirty':False}); self.assertEqual(clean['score'],100)
        repeat=self.post('/api/rerun',{'id':dirty['id'],'as_of':'2026-12-01','freshness':10}); self.assertEqual(repeat['snapshot_id'],dirty['snapshot_id'])
        files={}
        for t,cols in SCHEMA.items():
            s=io.StringIO(); w=csv.DictWriter(s,fieldnames=cols); w.writeheader(); w.writerows(demo(False)[t]); files[t]=s.getvalue()
            self.assertTrue(self.get('/api/sample?table='+t).decode('utf-8-sig').startswith(','.join(cols)))
        imported=self.post('/api/import',{'files':files,'label':'Test import'}); self.assertEqual(imported['score'],100)
        history = json.loads(self.get('/api/history'))
        self.assertEqual(len(history), 4)
        counts = {row['id']: row['issue_count'] for row in history}
        self.assertEqual(counts[dirty['id']], 185)
        self.assertEqual(counts[clean['id']], 0)
        self.assertEqual(json.loads(self.get('/api/audit?id='+str(dirty['id'])))['status'],'БЛОКИРОВКА')
        with self.assertRaises(HTTPError) as err: self.post('/api/import',{'files':{'clients':'bad'}})
        self.assertEqual(err.exception.code,400)
        self.assertEqual(len(json.loads(self.get('/api/history'))),4)
        with app.connect() as c: self.assertEqual(app.get_audit(c)['id'],imported['id']); self.assertEqual(len(app.get_bundle(c,imported['snapshot_id'])['claims']),180)

if __name__=='__main__': unittest.main(verbosity=2)
