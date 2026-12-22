"""Локальное зашифрованное хранилище и цепочки резервных копий."""
import base64, dbm.dumb, hashlib, json, os, re, secrets, sqlite3, zlib
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from warehouse import init, now

def digest(data):
    return hashlib.sha256(data).hexdigest()

def atomic(path,data):
    temp=path.with_suffix('.tmp')
    try:
        with temp.open('wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)

def memory(raw=None):
    c=sqlite3.connect(':memory:',check_same_thread=False)
    c.row_factory=sqlite3.Row
    if raw is not None:
        c.deserialize(raw)
    c.execute('PRAGMA temp_store=MEMORY')
    c.execute('PRAGMA secure_delete=ON')
    c.execute('PRAGMA foreign_keys=ON')
    return c

def schema(c):
    init(c)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(login TEXT PRIMARY KEY,role TEXT,salt BLOB,hash BLOB,created TEXT);
    CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,ts TEXT,actor TEXT,event TEXT,detail TEXT);
    CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,config TEXT);
    CREATE TABLE IF NOT EXISTS owners(sid INTEGER PRIMARY KEY,login TEXT);
    CREATE TABLE IF NOT EXISTS objects(
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT,kind TEXT,category TEXT,dept TEXT,
        owner TEXT,created TEXT,modified TEXT,accessed TEXT,sha TEXT,size INTEGER,
        packed INTEGER,content BLOB,state TEXT,request TEXT,confirmed INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS measurements(id INTEGER PRIMARY KEY,ts TEXT,payload TEXT);
    """)
    c.commit()

class Vault:
    def __init__(self,home):
        self.home=Path(home)
        self.home.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.back=self.home/'backups'
        self.back.mkdir(exist_ok=True)
        self.file=self.home/'warehouse.enc'
        key=self.home/'local.key'
        if not key.exists():
            if self.file.exists() or self.files():
                raise RuntimeError('Отсутствует local.key. Верните ключ из защищённой копии.')
            with key.open('xb') as f:
                os.chmod(key,0o600)
                f.write(AESGCM.generate_key(bit_length=256))
        self.cipher=AESGCM(key.read_bytes())
        self.db=memory(self.open(self.file.read_bytes(),'database') if self.file.exists() else None)
        schema(self.db)
        self.save()
        self.reindex()

    def seal(self,data,tag):
        nonce=os.urandom(12)
        return nonce+self.cipher.encrypt(nonce,data,tag.encode())

    def open(self,blob,tag):
        try:
            return self.cipher.decrypt(blob[:12],blob[12:],tag.encode())
        except (InvalidTag,ValueError):
            raise ValueError('Не удалось проверить целостность данных. Проверьте копию и ключ.') from None

    def save(self):
        self.db.commit()
        atomic(self.file,self.seal(self.db.serialize(),'database'))

    def rollback(self):
        self.db.close()
        self.db=memory(self.open(self.file.read_bytes(),'database'))
        self.reindex()

    def reindex(self):
        # DBM хранит документы по ключу измерения. При сбое индекс воспроизводим.
        with dbm.dumb.open(str(self.home/'series'),'n') as idx:
            for row in self.db.execute('SELECT * FROM measurements ORDER BY id DESC LIMIT 100'):
                k=str(row['id'])
                idx[k]=self.seal(row['payload'].encode(),'point:'+k)

    def series(self):
        with dbm.dumb.open(str(self.home/'series'),'r') as idx:
            return [json.loads(self.open(idx[k],'point:'+k.decode())) for k in sorted(idx.keys(),key=int)]

    def files(self):
        return sorted(p.stem for p in self.back.glob('*.dq') if re.fullmatch(r'\d{20}-[0-9a-f]{6}',p.stem))

    def packet(self,key):
        if key not in self.files():
            raise ValueError('Копия не найдена или отсутствует часть цепочки.')
        return json.loads(self.open((self.back/(key+'.dq')).read_bytes(),key))

    def listing(self):
        out=[]
        for key in reversed(self.files()):
            try:
                h=self.packet(key)
                out.append(dict(id=key,date=h['date'],base=h['base'],hash=h['hash'],
                                size=(self.back/(key+'.dq')).stat().st_size))
            except ValueError:
                out.append(dict(id=key,broken=True))
        return out

    def recover(self,key):
        chain=[]
        while key:
            if key in chain:
                raise ValueError('Ошибка в цепочке копий.')
            chain.append(key)
            key=self.packet(key)['base']
        result=bytearray()
        for k in reversed(chain):
            obj=self.packet(k)
            result=result[:obj['length']]
            if len(result)<obj['length']:
                result.extend(bytes(obj['length']-len(result)))
            for offset,block in obj['blocks']:
                b=zlib.decompress(base64.b64decode(block))
                result[offset:offset+len(b)]=b
            if digest(result)!=obj['hash']:
                raise ValueError('Контрольная сумма SHA-256 не совпадает.')
        if not result:
            raise ValueError('Укажите копию.')
        check=memory(bytes(result))
        try:
            if check.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or check.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Ошибка целостности SQLite.')
        finally:
            check.close()
        return bytes(result)

    def backup(self,incremental=False):
        from datetime import datetime,timezone
        base=None
        if incremental:
            if not self.files():
                raise ValueError('Сначала создайте полную копию.')
            base=self.files()[-1]
        old=self.recover(base) if base else b''
        raw=self.db.serialize()
        blocks=[]
        for i in range(0,len(raw),4096):
            b=raw[i:i+4096]
            if old[i:i+4096]!=b:
                blocks.append([i,base64.b64encode(zlib.compress(b)).decode()])
        packet=dict(date=now(),hash=digest(raw),length=len(raw),base=base,blocks=blocks)
        name=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')+'-'+secrets.token_hex(3)
        atomic(self.back/(name+'.dq'),self.seal(json.dumps(packet).encode(),name))
        self.recover(name)
        return name

    def restore(self,key):
        raw=self.recover(key)
        safety=self.backup()
        candidate=memory(raw)
        # Не откатываем пароли, права и журнал безопасности.
        for table in ('users','journal'):
            candidate.execute('DELETE FROM '+table)
            for row in self.db.execute('SELECT * FROM '+table):
                candidate.execute('INSERT INTO '+table+' VALUES('+','.join('?'*len(row))+')',tuple(row))
        candidate.commit()
        self.db.close()
        self.db=candidate
        self.reindex()
        return safety
