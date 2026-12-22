"""Insurance DQ. Локальный сервер, один процесс."""
import base64, binascii, csv, hashlib, hmac, io, json, os, re, secrets, sqlite3, threading, time, webbrowser
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import Response, JSONResponse
from starlette.concurrency import run_in_threadpool
from engine import SCHEMA, DEMO_DATE, demo, audit, export_issues, parse_csv
from warehouse import save, save_audit, get_audit, get_bundle, history, now
from store import Vault
import ecology as ec
from inventory import scan

ROOT=Path(__file__).resolve().parent
LIMIT=16*1024*1024
ROLES=('admin','steward','owner','auditor')

class Denied(Exception):pass

def hash_password(password,salt):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),salt,600000)

def log(c,actor,action,detail=''):
    c.execute('INSERT INTO journal(ts,actor,event,detail) VALUES(?,?,?,?)',(now(),actor,action,str(detail)[:500]))

def remember(c,who,r):
    c.execute('INSERT INTO owners VALUES(?,?)',(r['snapshot_id'],who))
    return r

def snapshot(c,user,rid=None):
    if user['role']=='owner':
        if rid is None:
            rid=c.execute('SELECT max(a.id) FROM audits a JOIN owners o ON a.snapshot_id=o.sid WHERE o.login=?',(user['login'],)).fetchone()[0]
        if not c.execute('SELECT 1 FROM audits a JOIN owners o ON a.snapshot_id=o.sid WHERE o.login=? AND a.id=?',(user['login'],rid)).fetchone():
            raise Denied('Нет доступа к этому снимку.')
    return get_audit(c,rid)

def measure(c):
    if c.execute('SELECT 1 FROM audits LIMIT 1').fetchone():
        m=ec.metrics(c,get_audit(c))
        point=dict(ts=m['ts'],score=m['score'],size=m['total']['size'],run=m['run'],parts=m['parts'])
        c.execute('INSERT INTO measurements(ts,payload) VALUES(?,?)',(now(),json.dumps(point)))

def cleanup(c):
    ids=ec.archive_due(c)
    if ids:
        log(c,'Система','Автоархивирование',str(ids))
        measure(c)
    return bool(ids)

class Service:
    def __init__(self,home):
        self.home=Path(home)
        self.lock=threading.RLock()
        self.sessions={}
        self.attempts=[]
        self.vault=None

    def start(self):
        if self.vault is None:self.vault=Vault(self.home)
        return self.vault

    def sweep(self):
        with self.lock:
            v=self.start()
            try:
                if cleanup(v.db):v.save();v.reindex()
            except Exception:
                v.rollback()
                raise

    def handle(self,op,d,token,write):
        with self.lock:
            v=self.start()
            c=v.db
            try:
                setup=not c.execute('SELECT 1 FROM users LIMIT 1').fetchone()
                user=None
                ts=time.monotonic()
                self.sessions={k:x for k,x in self.sessions.items() if x[1]>ts}
                if token in self.sessions:
                    row=c.execute('SELECT login,role FROM users WHERE login=?',(self.sessions[token][0],)).fetchone()
                    if row:user=dict(row)
                if op=='session' and not write:return dict(user=user,setup=setup)
                if op=='logout' and write:
                    self.sessions.pop(token,None)
                    if user:log(c,user['login'],'Выход');v.save()
                    return dict(logout=True)
                if op in ('login','register') and write:
                    self.attempts=[a for a in self.attempts if ts-a<60]
                    if len(self.attempts)>=12:raise Denied('Слишком много попыток. Подождите минуту.')
                    self.attempts.append(ts)
                    name=ec.text(d['login'],48).lower()
                    pw=d['password']
                    if not re.fullmatch(r'[\w.@-]{3,48}',name) or not isinstance(pw,str) or not 10<=len(pw)<=128:
                        raise ValueError('Логин от 3 символов без пробелов, пароль от 10 до 128 символов.')
                    row=c.execute('SELECT * FROM users WHERE login=?',(name,)).fetchone()
                    if op=='register':
                        if row:raise ValueError('Этот логин занят.')
                        if bool(d.get('setup'))!=setup:raise ValueError('Обновите страницу для регистрации.')
                        salt=secrets.token_bytes(16)
                        role='admin' if setup else 'owner'
                        c.execute('INSERT INTO users VALUES(?,?,?,?,?)',(name,role,salt,hash_password(pw,salt),now()))
                        if setup:self.seed(c,name)
                        else:remember(c,name,save(c,demo(),'Демо: исходное',DEMO_DATE,30))
                        log(c,name,'Регистрация',role)
                    else:
                        actual=hash_password(pw,row['salt'] if row else bytes(16))
                        if not row or not hmac.compare_digest(row['hash'],actual):
                            log(c,name if row else 'Гость','Отказ во входе');v.save()
                            raise Denied('Неверный логин или пароль.')
                        role=row['role']
                    self.attempts.pop()
                    log(c,name,'Вход',role)
                    if cleanup(c) or setup:v.reindex()
                    v.save()
                    sid=secrets.token_urlsafe(32)
                    self.sessions.pop(token,None)
                    self.sessions[sid]=(name,ts+8*3600)
                    return dict(cookie=sid,login=name,role=role)
                if not user:return JSONResponse({'error':'Необходимо войти в систему.'},401)
                if user['role']=='auditor' and write:raise Denied('Аудитор может только просматривать данные.')
                before=c.total_changes
                if op in ('catalog','eco') and cleanup(c):v.reindex()
                out=self.action(v,user,op,d,write)
                if c!=v.db or v.db.total_changes!=before:
                    if op in ('import','rerun','demo','edit-row','settings','scan','upload','update','object','download','measure'):
                        measure(v.db)
                    v.save()
                    v.reindex()
                return out
            except Exception:
                if v.db.in_transaction or c!=v.db:v.rollback()
                raise

    def seed(self,c,name):
        legacy=ROOT/'warehouse.sqlite3'
        if legacy.is_file() and legacy.stat().st_size<=128*1024**2:
            old=sqlite3.connect(legacy.as_uri()+'?mode=ro',uri=True)
            old.row_factory=sqlite3.Row
            try:
                old.execute('PRAGMA trusted_schema=OFF')
                mapping={}
                for item in old.execute('SELECT id,snapshot_id FROM audits ORDER BY id'):
                    r=get_audit(old,item['id'])
                    sid=item['snapshot_id']
                    if sid not in mapping:
                        bundle=get_bundle(old,sid)
                        run=remember(c,name,save(c,bundle,str(r['label'])[:100],r['as_of'],r['freshness']))
                        mapping[sid]=run['snapshot_id']
                    else:
                        new=mapping[sid]
                        run=save_audit(c,new,audit(get_bundle(c,new),r['as_of'],r['freshness']),r['label'])
                    c.execute('UPDATE audits SET created_at=? WHERE id=?',(r['created_at'],run['id']))
                log(c,name,'Перенос прежней базы',f'Снимков: {len(mapping)}')
            finally:old.close()
        if not c.execute('SELECT 1 FROM audits').fetchone():
            remember(c,name,save(c,demo(),'Демо: исходное',DEMO_DATE,30))
        ec.sample(c,demo(),name)
        cleanup(c)
        measure(c)

    def action(self,v,u,op,d,write):
        c=v.db
        who,role=u['login'],u['role']
        owner=who if role=='owner' else None
        admin=role=='admin'
        if op in ('role','users','backup','backups','check','restore','scan') and not admin:raise Denied('Только для администратора.')
        if op in ('journal','settings','measure') and owner:raise Denied('Недостаточно прав.')
        if op=='settings' and role not in ('admin','steward'):raise Denied('Недостаточно прав.')
        def selected():return snapshot(c,u,int(d['id']) if d.get('id') else None)
        def obj():
            item=c.execute('SELECT * FROM objects WHERE id=?',(int(d['id']),)).fetchone()
            if not item or (owner and item['owner']!=who):raise Denied('Объект недоступен.')
            return item
        if not write:
            if op=='schema':return SCHEMA
            if op=='audit':
                r=selected()
                log(c,who,'Открытие аудита',r['id'])
                return r
            if op=='history':return history(c,owner)
            if op in ('report','export','eco-report'):
                r=selected()
                log(c,who,'Экспорт',op+' №'+str(r['id']))
                if op=='export':return attachment(export_issues(r),'violations.csv','text/csv')
                if op=='eco-report':
                    r=ec.metrics(c,r,owner)
                    r['candidates_list']=[x for x in ec.rows(c,owner) if x['candidate']]
                    r['series']=v.series() if not owner else []
                return attachment(json.dumps(r,ensure_ascii=False,indent=2),op+'.json','application/json')
            if op=='sample':
                t=d['table']
                if t not in SCHEMA:raise ValueError('Нет такой таблицы.')
                s=io.StringIO();w=csv.DictWriter(s,fieldnames=SCHEMA[t]);w.writeheader();w.writerows(demo()[t])
                return attachment('\ufeff'+s.getvalue(),t+'.csv','text/csv')
            if op=='bundle':
                r=selected()
                log(c,who,'Просмотр таблиц',r['snapshot_id'])
                return get_bundle(c,r['snapshot_id'])
            if op=='catalog':
                log(c,who,'Просмотр каталога')
                return ec.rows(c,owner)
            if op=='download':
                row=obj()
                if not row['content'] and row['size']:raise ValueError('Данные повреждены.')
                if ec.digest(row['content'])!=row['sha']:raise ValueError('Не совпадает SHA-256.')
                if role!='auditor':c.execute('UPDATE objects SET accessed=? WHERE id=?',(now(),row['id']))
                log(c,who,'Чтение объекта',row['id'])
                from urllib.parse import quote
                return attachment(row['content'],quote(Path(row['name']).name),'application/octet-stream')
            if op=='eco':
                result=ec.metrics(c,selected(),owner)
                result['series']=v.series() if not owner else []
                return result
            if op=='journal':return [dict(x) for x in c.execute('SELECT * FROM journal ORDER BY id DESC LIMIT 1000')]
            if op=='users':return [dict(x) for x in c.execute('SELECT login,role,created FROM users')]
            if op=='backups':return v.listing()
            raise ValueError('Неизвестный раздел.')
        if op in ('demo','import','rerun','edit-row'):
            dt=d.get('as_of',DEMO_DATE);days=d.get('freshness',30)
            if op=='demo':
                flag=d.get('dirty',True)
                r=remember(c,who,save(c,demo(flag),'Демо: исходное' if flag else 'Демо: эталонное',dt,days))
            elif op=='import':
                files=d['files']
                b={k:parse_csv(files[k],k) for k in SCHEMA}
                r=remember(c,who,save(c,b,ec.text(d['label'],100),dt,days))
                for k in SCHEMA:ec.add(c,k+'.csv',files[k].encode(),who,dept='Импорт CSV',modified=d.get('modified',{}).get(k))
            else:
                old=selected()
                sid=old['snapshot_id']
                b=get_bundle(c,sid)
                if op=='rerun':
                    r=save_audit(c,sid,audit(b,dt,days),old['label'])
                else:
                    t=d['table']; pos=int(d['pos']);action=d['action']
                    if t not in SCHEMA:raise ValueError('Неизвестная таблица.')
                    if action=='add':b[t].append(d['row'])
                    elif not 0<=pos<len(b[t]):raise ValueError('Неверная строка.')
                    elif action=='change':b[t][pos]=d['row']
                    elif action=='remove' and d.get('confirm') is True:b[t].pop(pos)
                    else:raise ValueError('Подтвердите изменение.')
                    log(c,who,'Изменение строки',f'{action} {t} №{pos+1}, исходный снимок {sid}')
                    r=remember(c,who,save(c,b,'Редакция снимка №'+str(sid),old['as_of'],old['freshness']))
            log(c,who,{'demo':'Демо','import':'Импорт CSV','rerun':'Повторный аудит','edit-row':'Новая редакция'}[op],f"Аудит №{r['id']} • {r['label']}")
            return r
        if op=='scan':
            count,skipped=scan(c,ROOT/'inbox',who,d['category'],d['dept'])
            log(c,who,'Сканирование inbox',f'Добавлено: {count}, пропущено: {skipped}')
            cleanup(c)
            return dict(message=f'Добавлено: {count}. Без изменений: {skipped}.')
        if op=='upload':
            if not 1<=len(d['files'])<=80:raise ValueError('Выберите от 1 до 80 файлов.')
            for item in d['files']:
                data=base64.b64decode(item['data'],validate=True)
                n=ec.add(c,item['name'],data,who,d['category'],d['dept'],item['modified'])
                log(c,who,'Инвентаризация',f"№{n} • {item['name']}")
        elif op=='update':
            x=obj()
            if d['category'] not in ec.CATEGORIES:raise ValueError('Неизвестная категория.')
            name=ec.text(d['name'],300)
            c.execute('UPDATE objects SET name=?,kind=?,dept=?,category=? WHERE id=?',
                      (name,Path(name).suffix[1:].lower()[:20] or 'без типа',ec.text(d['dept']),d['category'],x['id']))
            log(c,who,'Правка метаданных',f"№{x['id']} • {name} • {d['category']} • {d['dept']}")
        elif op=='object':
            x=obj();a=d['action'];key=x['id']
            if a in ('ask-archive','ask-delete','cancel'):
                c.execute('UPDATE objects SET request=? WHERE id=?',(a[4:] if a!='cancel' else '',key))
            elif a=='confirm' and role in ('admin','steward'):
                if not any(i['id']==key and i['duplicate'] for i in ec.rows(c)):raise ValueError('Дубликат больше не обнаружен.')
                c.execute('UPDATE objects SET confirmed=1 WHERE id=?',(key,))
            elif a in ('archive','return') and admin:
                if a=='return' and any(i['id']==key and i['expired'] for i in ec.rows(c)):raise ValueError('Сначала увеличьте срок хранения категории.')
                c.execute("UPDATE objects SET state=?,request='' WHERE id=?",('archive' if a=='archive' else 'active',key))
            elif a=='delete' and admin:
                if d.get('confirm')!=str(key) or x['state']!='archive':
                    raise ValueError('Удаление возможно только из архива после подтверждения номера объекта.')
                c.execute('DELETE FROM objects WHERE id=?',(key,))
            else:raise Denied('Операция недоступна для этой роли.')
            log(c,who,{'archive':'Архивирование','return':'Возврат','delete':'Удаление из каталога','confirm':'Подтверждение дубля','ask-delete':'Заявка на удаление','ask-archive':'Заявка в архив','cancel':'Отмена заявки'}[a],f"№{key} • {x['name']}")
        elif op=='settings':
            ec.configure(c,d)
            log(c,who,'Изменение параметров',json.dumps(ec.config(c),ensure_ascii=False))
        elif op=='measure':
            log(c,who,'Замер экологичности','По последнему аудиту')
        elif op=='role':
            if d['login']==who or d['role'] not in ROLES:raise ValueError('Изменять собственную роль нельзя.')
            if not c.execute('UPDATE users SET role=? WHERE login=?',(d['role'],d['login'])).rowcount:raise ValueError('Пользователь не найден.')
            if d['role']=='owner' and not c.execute('SELECT 1 FROM owners WHERE login=?',(d['login'],)).fetchone():
                remember(c,d['login'],save(c,demo(),'Демо: исходное',DEMO_DATE,30))
            self.sessions={s:t for s,t in self.sessions.items() if t[0]!=d['login']}
            log(c,who,'Назначение роли',d['login']+' → '+d['role'])
        elif op=='backup':
            key=v.backup(d['kind']=='inc')
            log(c,who,'Создание копии',key)
            return dict(message='Копия создана. SHA-256 и целостность SQLite проверены.')
        elif op=='check':
            v.recover(d['key']);log(c,who,'Проверка резервной копии',d['key'])
            return dict(message='Контрольные суммы цепочки и структура SQLite в порядке.')
        elif op=='restore':
            if d.get('confirm')!='ВОССТАНОВИТЬ':raise ValueError('Не подтверждено восстановление.')
            safety=v.restore(d['key'])
            # Учётные записи, созданные после копии, сохраняют доступ к своему демоснимку.
            for row in v.db.execute("SELECT login FROM users WHERE role='owner' AND login NOT IN (SELECT login FROM owners)").fetchall():
                remember(v.db,row['login'],save(v.db,demo(),'Демо: исходное',DEMO_DATE,30))
            log(v.db,who,'Восстановление',d['key']+' • страховочная копия '+safety)
            self.sessions.clear()
            return dict(message='Данные восстановлены. Войдите заново.')
        else:raise ValueError('Неизвестная операция.')
        cleanup(c)
        return dict(ok=True)

def attachment(data,name,mime):
    return Response(data,media_type=mime,headers={'Content-Disposition':"attachment; filename*=UTF-8''"+name})

def create_app(path):
    service=Service(path)
    @asynccontextmanager
    async def lifespan(app):
        stop=threading.Event()
        def schedule():
            while not stop.wait(600):
                try:service.sweep()
                except Exception:print('Не удалось выполнить автоматическое архивирование.')
        service.start()
        th=threading.Thread(target=schedule,daemon=True);th.start()
        yield
        stop.set();th.join()
        service.vault.db.close()
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.service=service

    @app.middleware('http')
    async def local(req,call_next):
        host=req.headers.get('host','')
        if not re.fullmatch(r'(127\.0\.0\.1|localhost)(:\d+)?',host) or req.headers.get('origin') not in (None,'http://'+host):
            return JSONResponse({'error':'Откройте локальный адрес приложения.'},403)
        response=await call_next(req)
        response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/')
    def page(req:Request):
        auth=service.handle('session',{},req.cookies.get('dq'),False)
        return Response((ROOT/('index.html' if auth['user'] else 'login.html')).read_bytes(),media_type='text/html')
    @app.get('/fonts/{name}')
    def font(name:str):
        if name not in ('IBMPlexSans_400Regular.ttf','IBMPlexSans_700Bold.ttf','Manrope_700Bold.ttf'):return Response(status_code=404)
        return Response((ROOT/'fonts'/name).read_bytes(),media_type='font/ttf')
    @app.get('/ui/{name}')
    def assets(name:str):
        if name not in ('main.js','login.js','eco.js','style.css'):return Response(status_code=404)
        return Response((ROOT/name).read_bytes(),media_type='text/css' if name.endswith('.css') else 'text/javascript')
    @app.api_route('/api/{op}',methods=['GET','POST'])
    async def route(req:Request,op:str):
        try:
            write=req.method=='POST'
            d=dict(req.query_params)
            if write:
                if req.headers.get('content-type','').split(';')[0]!='application/json':raise ValueError('Ожидается JSON.')
                raw=bytearray()
                async for chunk in req.stream():
                    raw.extend(chunk)
                    if len(raw)>LIMIT:raise ValueError('Превышен размер запроса (16 МиБ).')
                d=json.loads(raw)
                if not isinstance(d,dict):raise ValueError('Некорректный запрос.')
            out=await run_in_threadpool(service.handle,op,d,req.cookies.get('dq'),write)
            if isinstance(out,Response):return out
            cookie=out.pop('cookie',None) if isinstance(out,dict) else None
            response=JSONResponse(out)
            if cookie:response.set_cookie('dq',cookie,httponly=True,samesite='strict',max_age=28800)
            if op in ('logout','restore'):response.delete_cookie('dq')
            return response
        except Denied as e:return JSONResponse({'error':str(e)},403)
        except (ValueError,csv.Error) as e:return JSONResponse({'error':str(e)[:250]},400)
        except (KeyError,AttributeError,TypeError,OverflowError,RecursionError):return JSONResponse({'error':'Проверьте поля и формат данных.'},400)
        except (sqlite3.Error,OSError):return JSONResponse({'error':'Ошибка хранилища. Проверьте права, свободное место и резервные копии.'},500)
    return app

if __name__=='__main__':
    import argparse,uvicorn
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--no-browser',action='store_true')
    args=p.parse_args()
    address='http://127.0.0.1:'+str(args.port)
    print('Insurance DQ | '+address+' | Ctrl+C для остановки',flush=True)
    if not args.no_browser:threading.Timer(1.3,lambda:webbrowser.open(address)).start()
    uvicorn.run(create_app(ROOT/'data'),host='127.0.0.1',port=args.port,access_log=False)
