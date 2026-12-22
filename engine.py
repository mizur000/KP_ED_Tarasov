"""Deterministic data quality audit for a model insurance warehouse."""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import csv, io, re

SCHEMA = {
    'clients': ['client_id','region','email','updated_at'],
    'policies': ['policy_id','client_id','product','start_date','end_date','premium','updated_at'],
    'claims': ['claim_id','policy_id','event_date','status','payout','updated_at'],
    'ledger': ['claim_id','approved_payout'],
}
DIMENSIONS = {'Полнота': .20,'Уникальность': .15,'Валидность': .15,'Согласованность': .20,'Актуальность': .15,'Точность': .15}
PRODUCTS = {'ОСАГО','КАСКО','ДМС','Имущество'}
STATUSES = {'NEW','REVIEW','PAID','REJECTED'}
LIMIT = 20000
DEMO_DATE = '2026-12-01'


def as_date(s):
    try:
        d = date.fromisoformat(s)
        return d if d.isoformat() == s else None
    except (ValueError, TypeError): return None


def money(s):
    try:
        v = Decimal(s)
        return v if v.is_finite() and v >= 0 and v <= Decimal('1000000000000') and v == v.quantize(Decimal('.01')) else None
    except (InvalidOperation, ValueError, TypeError): return None


def validate_bundle(bundle):
    if not isinstance(bundle, dict) or set(bundle) != set(SCHEMA):
        raise ValueError('Необходимы ровно четыре таблицы: clients, policies, claims, ledger.')
    result = {}
    for t, cols in SCHEMA.items():
        rows = bundle[t]
        if not isinstance(rows, list) or len(rows) > LIMIT:
            raise ValueError(f'{t}: требуется массив не более {LIMIT} строк.')
        result[t] = []
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or set(row) != set(cols):
                raise ValueError(f'{t}, строка {i}: не совпадает набор полей.')
            if any(not isinstance(v,str) or len(v)>500 for v in row.values()):
                raise ValueError(f'{t}, строка {i}: значения должны быть строками длиной до 500 символов.')
            result[t].append({k: row[k].strip() for k in cols})
    return result


def parse_csv(text, table):
    if table not in SCHEMA or not isinstance(text,str): raise ValueError('Некорректный CSV.')
    rd = csv.DictReader(io.StringIO(text.lstrip('\ufeff')), strict=True)
    if rd.fieldnames != SCHEMA[table]:
        raise ValueError(f'{table}: ожидаются заголовки {", ".join(SCHEMA[table])}.')
    rows = []
    for row in rd:
        if None in row or None in row.values():
            raise ValueError(f'{table}.csv, строка {rd.line_num}: неверное число столбцов.')
        if len(rows) >= LIMIT:
            raise ValueError(f'{table}.csv: превышен лимит в {LIMIT} строк данных.')
        rows.append(row)
    return rows


def demo(dirty=True):
    clients = [dict(client_id=f'C{i:04}',region=['Москва','Татарстан','Свердловская область'][i%3],email=f'client{i}@example.test',updated_at='2026-11-25') for i in range(1,201)]
    policies = [dict(policy_id=f'P{i:04}',client_id=f'C{(i-1)%200+1:04}',product=sorted(PRODUCTS)[i%4],start_date='2026-01-01',end_date='2026-12-31',premium=str(6000+i*50),updated_at='2026-11-26') for i in range(1,301)]
    claims = [dict(claim_id=f'K{i:04}',policy_id=f'P{i:04}',event_date='2026-10-15',status='PAID',payout=str(10000+i*100),updated_at='2026-11-27') for i in range(1,181)]
    ledger = [dict(claim_id=r['claim_id'],approved_payout=r['payout']) for r in claims]
    if dirty:
        for r in clients[:12]: r['email']=''
        for r in clients[12:20]: r['email']='invalid'
        clients[20]['client_id']=clients[21]['client_id']
        for r in clients[22:42]: r['updated_at']='2026-09-01'
        for r in policies[:9]: r['premium']=''
        for r in policies[9:15]: r['premium']='-500'
        for r in policies[15:23]: r['product']='UNKNOWN'
        policies[23]['policy_id']=policies[24]['policy_id']
        for r in policies[25:37]: r['client_id']='C9999'
        for r in policies[37:51]: r['updated_at']='2026-09-01'
        for r in claims[:10]: r['policy_id']='P9999'
        for r in claims[10:22]: r['event_date']='2027-01-15'
        for r in claims[25:33]: r['status']='REJECTED'
        for r in claims[33:48]: r['payout']=str(int(r['payout'])+500)
        for r in claims[48:53]: r['payout']='-1'
        for r in claims[53:61]: r['updated_at']='2026-09-01'
        ledger.pop(60)
        ledger.append(dict(ledger[61]))
    return dict(clients=clients,policies=policies,claims=claims,ledger=ledger)


def audit(bundle, as_of=DEMO_DATE, freshness=30):
    b=validate_bundle(bundle)
    ref=as_date(as_of)
    if ref is None or type(freshness) is not int or not 1<=freshness<=365:
        raise ValueError('Дата оценки: ГГГГ-ММ-ДД; срок актуальности: 1–365 дней.')
    indexes={t:Counter(r[SCHEMA[t][0]] for r in rows) for t,rows in b.items()}
    lookup={t:{r[SCHEMA[t][0]]:r for r in rows if r[SCHEMA[t][0]] and indexes[t][r[SCHEMA[t][0]]]==1} for t,rows in b.items()}
    rules=[]; issues=[]
    def rule(code,dim,table,title,critical,check,action):
        rows=b[table]; failed=0
        for i,r in enumerate(rows,1):
            if not check(r):
                failed+=1
                issues.append(dict(rule=code,dimension=dim,table=table,row=i,key=r[SCHEMA[table][0]],critical=critical,description=title,action=action))
        score=100*(len(rows)-failed)/len(rows) if rows else None
        rules.append(dict(id=code,dimension=dim,table=table,title=title,critical=critical,checked=len(rows),failed=failed,score=score,action=action))
    def required(*keys): return lambda r: all(r[k] for k in keys)
    def unique(t): return lambda r: bool(r[SCHEMA[t][0]]) and indexes[t][r[SCHEMA[t][0]]]==1
    def fresh(r):
        d=as_date(r['updated_at']); return d is not None and 0<=(ref-d).days<=freshness
    def policy_valid(r):
        s,e=as_date(r['start_date']),as_date(r['end_date'])
        p=money(r['premium']); return r['product'] in PRODUCTS and s is not None and e is not None and s<=e and p is not None and p>0
    def claim_valid(r):
        p=money(r['payout']); return r['status'] in STATUSES and as_date(r['event_date']) is not None and p is not None and (r['status']=='PAID' or p==0)
    def claim_link(r):
        pol=lookup['policies'].get(r['policy_id']); d=as_date(r['event_date'])
        if not pol or d is None: return False
        s,e=as_date(pol['start_date']),as_date(pol['end_date']); return s is not None and e is not None and s<=d<=e
    def accuracy(r):
        refrow=lookup['ledger'].get(r['claim_id']); v=money(r['payout']); expected=money(refrow['approved_payout']) if refrow else None
        return v is not None and expected is not None and v==expected
    rule('R01','Полнота','clients','Заполнены ID, регион и email',False,required('client_id','region','email'),'Запросить недостающие реквизиты в источнике.')
    rule('R02','Полнота','policies','Заполнены ключи, продукт, даты и премия',False,required('policy_id','client_id','product','start_date','end_date','premium'),'Восстановить обязательные поля по договору.')
    rule('R03','Уникальность','clients','Ключ клиента непуст и уникален',False,unique('clients'),'Разобрать дубли и выбрать эталонную запись.')
    rule('R04','Уникальность','policies','Ключ договора непуст и уникален',True,unique('policies'),'Устранить конфликт идентификаторов договоров.')
    rule('R05','Валидность','clients','Email соответствует учебному формату',False,lambda r: bool(re.fullmatch(r'[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+',r['email'])),'Проверить формат адреса; не считать это проверкой доставки.')
    rule('R06','Валидность','policies','Допустимы продукт, период и премия',False,policy_valid,'Сверить справочник, даты и положительную премию.')
    rule('R07','Согласованность','policies','Договор связан с одним клиентом',True,lambda r: r['client_id'] in lookup['clients'],'Восстановить однозначную ссылку на клиента.')
    rule('R08','Согласованность','claims','Убыток связан с договором и входит в период',True,claim_link,'Сверить договор и дату страхового события.')
    rule('R09','Актуальность','clients','Клиент обновлён в допустимый срок',False,fresh,'Обновить клиентскую запись из источника.')
    rule('R10','Актуальность','policies','Договор обновлён в допустимый срок',False,fresh,'Проверить задержку загрузки договоров.')
    rule('R11','Точность','claims','Выплата совпадает с однозначным эталоном',True,accuracy,'Сверить сумму с независимым реестром; устранить пропуски и дубли эталона.')
    rule('R12','Валидность','claims','Допустимы статус, дата и сумма выплаты',False,claim_valid,'Проверить сумму и статус; непроведённая выплата должна быть нулевой.')
    rule('R13','Уникальность','claims','Ключ убытка непуст и уникален',True,unique('claims'),'Устранить дубли страховых случаев.')
    rule('R14','Актуальность','claims','Убыток обновлён в допустимый срок',False,fresh,'Проверить загрузку реестра убытков.')
    metrics={}
    for d,w in DIMENSIONS.items():
        rr=[r for r in rules if r['dimension']==d]
        metrics[d]=None if any(r['score'] is None for r in rr) else sum(r['score'] for r in rr)/len(rr)
    score=None if any(v is None for v in metrics.values()) else sum(metrics[d]*w for d,w in DIMENSIONS.items())
    critical=sum(r['failed'] for r in rules if r['critical'])
    status='НЕТ ДАННЫХ' if score is None else 'БЛОКИРОВКА' if critical or score<90 else 'ВНИМАНИЕ' if score<95 else 'НОРМА'
    affected=len({(i['table'],i['row']) for i in issues})
    return dict(as_of=as_of,freshness=freshness,metrics=metrics,weights=DIMENSIONS,score=score,status=status,rules=rules,issues=issues,critical=critical,affected=affected,counts={t:len(v) for t,v in b.items()})


def export_issues(result):
    out=io.StringIO(); fields=['rule','dimension','table','row','key','critical','description','action']
    w=csv.DictWriter(out,fieldnames=fields); w.writeheader()
    for i in result['issues']:
        # Prevent spreadsheet formula injection, including untrusted identifiers.
        w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in i.items()})
    return '\ufeff'+out.getvalue()
