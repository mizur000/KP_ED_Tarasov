import os, tempfile, unittest, sqlite3, shutil
from pathlib import Path
from unittest.mock import patch
import app
from store import Vault
from warehouse import init,save,get_audit
from engine import demo,DEMO_DATE

class LocalStorageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        mock=patch.object(app,'ROOT',self.root)
        mock.start()
        self.addCleanup(mock.stop)
    def create(self):
        s=app.Service(self.root/'data')
        self.addCleanup(lambda:s.vault.db.close())
        key=s.handle('register',{'login':'student','password':'test-account','setup':True},None,True)['cookie']
        return s,key
    def test_legacy(self):
        f=self.root/'warehouse.sqlite3'
        c=sqlite3.connect(f)
        init(c)
        save(c,demo(False),'Эталон',DEMO_DATE,30)
        c.commit();c.close()
        contents=f.read_bytes()
        s,k=self.create()
        self.assertEqual(s.handle('audit',{},k,False)['score'],100)
        self.assertEqual(f.read_bytes(),contents)
    def test_scan(self):
        folder=self.root/'inbox';folder.mkdir()
        f=folder/'first.txt'
        f.write_bytes(b'old')
        s,k=self.create()
        def scan():return s.handle('scan',dict(category='Отчёты',dept='Отдел'),k,True)
        scan();scan()
        self.assertEqual(len(s.handle('catalog',{},k,False)),9)
        f.write_bytes(b'new')
        scan()
        files=s.handle('catalog',{},k,False)
        self.assertTrue(files[-1]['version'])
        self.assertEqual(f.read_bytes(),b'new')
    def test_restart(self):
        s,k=self.create()
        s.handle('demo',{'dirty':False},k,True)
        s.vault.db.close()
        v=Vault(self.root/'data')
        self.addCleanup(v.db.close)
        self.assertEqual(get_audit(v.db)['score'],100)
        self.assertEqual(v.series()[-1]['parts'][-1],100)
    def test_rollback(self):
        s,k=self.create()
        with self.assertRaises(ValueError):
            s.handle('upload',{'files':[{'name':'ok.csv','data':'YQ==','modified':None},{'name':'','data':'YQ==','modified':None}],'category':'Отчёты','dept':'Test'},k,True)
        self.assertEqual(len(s.handle('catalog',{},k,False)),8)
