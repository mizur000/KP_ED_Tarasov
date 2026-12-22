"""HTTP-интеграция с настоящим сервером и изолированной временной базой."""
import csv, io, json, tempfile, threading, unittest, time, socket
from pathlib import Path
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
import uvicorn
import app
from engine import SCHEMA,demo

class ApiTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.service=app.create_app(self.root)
        sock=socket.socket()
        sock.bind(('127.0.0.1',0))
        self.url='http://127.0.0.1:'+str(sock.getsockname()[1])
        self.server=uvicorn.Server(uvicorn.Config(self.service,log_level='error',loop='asyncio'))
        thread=threading.Thread(target=self.server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        self.addCleanup(self.stop,thread,sock)
        for _ in range(500):
            if self.server.started:break
            time.sleep(.01)
        self.browser=build_opener(HTTPCookieProcessor())
        self.post('/api/register',{'login':'teacher','password':'local-test-123','setup':True})
    def stop(self,thread,sock):
        self.server.should_exit=True
        thread.join(timeout=8)
        sock.close()
    def get(self,path):
        with self.browser.open(self.url+path,timeout=10) as r:return r.read()
    def post(self,path,data):
        with self.browser.open(Request(self.url+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'}),timeout=10) as r:return json.load(r)
    def test_denied(self):
        self.post('/api/logout',{})
        for endpoint in ['audit','history','catalog','eco','journal','backups','schema']:
            with self.assertRaises(HTTPError) as err:self.get('/api/'+endpoint)
            self.assertEqual(err.exception.code,401)
        with self.assertRaises(HTTPError):self.post('/api/login',{'login':'teacher','password':'invalid-password'})
    def test_role_boundaries(self):
        administrator=self.browser
        self.browser=build_opener(HTTPCookieProcessor())
        credentials={'login':'trainee','password':'local-test-123'}
        self.post('/api/register',credentials)
        self.assertEqual(json.loads(self.get('/api/catalog')),[])
        with self.assertRaises(HTTPError):self.get('/api/audit?id=1')
        with self.assertRaises(HTTPError):self.post('/api/backup',{'kind':'full'})
        other=self.browser
        self.browser=administrator
        self.post('/api/role',{'login':'trainee','role':'auditor'})
        self.browser=other
        self.post('/api/login',credentials)
        self.assertTrue(json.loads(self.get('/api/catalog')))
        for action in ('settings','demo','edit-row','object','upload','update'):
            with self.assertRaises(HTTPError) as err:self.post('/api/'+action,{})
            self.assertEqual(err.exception.code,403)
    def test_snapshots(self):
        first=json.loads(self.get('/api/audit'))
        data=json.loads(self.get('/api/bundle'))['clients'][0]
        data['email']='demo@example.test'
        new=self.post('/api/edit-row',{'id':first['id'],'action':'change','pos':0,'row':data,'table':'clients'})
        self.assertNotEqual(first['snapshot_id'],new['snapshot_id'])
        self.assertEqual(json.loads(self.get('/api/bundle?id=1'))['clients'][0]['email'],'')
        self.assertEqual(json.loads(self.get('/api/bundle'))['clients'][0]['email'],data['email'])
    def test_catalog(self):
        data={'name':'A.txt','modified':'2026-01-02T00:00:00Z','data':'SGVsbG8='}
        self.post('/api/upload',{'dept':'Тест','category':'Отчёты','files':[data,data]})
        files=json.loads(self.get('/api/catalog'))
        self.assertEqual(files[-1]['duplicate'],files[-2]['id'])
        key=files[-1]['id']
        self.assertEqual(self.get('/api/download?id='+str(key)),b'Hello')
        self.post('/api/object',{'id':key,'action':'confirm'})
        with self.assertRaises(HTTPError):self.post('/api/object',{'id':key,'action':'delete','confirm':str(key)})
        self.post('/api/object',{'id':key,'action':'archive'})
        with self.assertRaises(HTTPError):self.post('/api/object',{'id':key,'action':'delete'})
        self.post('/api/object',{'id':key,'action':'delete','confirm':str(key)})
        self.assertEqual(len(json.loads(self.get('/api/catalog'))),len(files)-1)
        self.assertIn('Удаление из каталога',self.get('/api/journal').decode())
    def test_ecology(self):
        m=json.loads(self.get('/api/eco'))
        self.assertEqual((m['objects'],m['ndup'],m['ndark'],m['nexpired']),(8,1,3,1))
        self.assertAlmostEqual(m['score'],sum(w*n for w,n in zip([.15,.25,.2,.4],m['parts'])))
        self.assertGreater(m['projected'],m['score'])
        self.assertLess(m['overlap']['size'],m['duplicates']['size']+m['dark']['size'])
        settings=m['settings'];settings['price']*=2;settings['retention']['Рабочие']=10
        self.post('/api/settings',settings)
        after=json.loads(self.get('/api/eco'))
        self.assertAlmostEqual(after['total']['rub'],2*m['total']['rub'])
        self.assertEqual(after['archived'],5)
        self.assertGreater(len(after['series']),len(m['series']))
    def test_restore(self):
        with self.assertRaises(HTTPError):self.post('/api/backup',{'kind':'inc'})
        self.post('/api/backup',{'kind':'full'})
        self.post('/api/demo',{'dirty':False})
        self.post('/api/backup',{'kind':'inc'})
        copies=json.loads(self.get('/api/backups'))
        self.assertEqual(copies[0]['base'],copies[1]['id'])
        self.post('/api/demo',{'dirty':True})
        self.post('/api/check',{'key':copies[0]['id']})
        self.post('/api/restore',{'key':copies[0]['id'],'confirm':'ВОССТАНОВИТЬ'})
        self.post('/api/login',{'login':'teacher','password':'local-test-123'})
        self.assertEqual(json.loads(self.get('/api/audit'))['score'],100)
        self.assertEqual(len(json.loads(self.get('/api/history'))),2)
        self.assertEqual(len(json.loads(self.get('/api/backups'))),3)
        self.post('/api/restore',{'key':copies[1]['id'],'confirm':'ВОССТАНОВИТЬ'})
        self.post('/api/login',{'login':'teacher','password':'local-test-123'})
        self.assertEqual(len(json.loads(self.get('/api/history'))),1)
    def test_damaged_copy(self):
        self.post('/api/backup',{'kind':'full'})
        full=next((self.root/'backups').glob('*.dq'))
        full.write_bytes(full.read_bytes()[:-2])
        with self.assertRaises(HTTPError):self.post('/api/check',{'key':full.stem})
        self.assertEqual(len(json.loads(self.get('/api/audit'))['issues']),185)
        self.assertNotIn(b'SQLite format', (self.root/'warehouse.enc').read_bytes())
    def test_local_fonts(self):
        html = self.get('/ui/style.css').decode('utf-8')
        for font in ('Manrope_700Bold.ttf', 'IBMPlexSans_400Regular.ttf', 'IBMPlexSans_700Bold.ttf'):
            path = '/fonts/' + font
            self.assertIn(path, html)
            with self.browser.open(self.url + path, timeout=10) as response:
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
        self.assertEqual(json.loads(self.get('/api/audit'))['id'],imported['id'])
        self.assertEqual(len(json.loads(self.get('/api/bundle'))['claims']),180)

if __name__=='__main__':unittest.main(verbosity=2)
