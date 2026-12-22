const roles={admin:'Администратор',steward:'Специалист по данным',owner:'Владелец',auditor:'Аудитор'};
const categories=['Рабочие','Отчёты','Резервные','Производные'];
const num=(n,k=2)=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:k});
const bytes=n=>n>=1e6?num(n/1e6)+' МБ':n>=1000?num(n/1000)+' КБ':n+' Б';
const dateTime=s=>new Date(s).toLocaleString('ru-RU');
const options=(a,v)=>Object.entries(a).map(([k,t])=>`<option value="${esc(k)}" ${k==v?'selected':''}>${esc(t)}</option>`).join('');
const choices=(arr,v)=>options(Object.fromEntries(arr.map(x=>[x,x])),v);
const btn=(id,t,primary=false)=>`<button type="button" id="${id}" class="${primary?'primary':''}">${t}</button>`;
const field=(key,label,value='',type='text',extra='')=>`<label>${label}<input type="${type}" name="${key}" value="${esc(value)}" ${extra}></label>`;
const pick=(label,key,opt)=>`<label>${label}<select name="${key}">${opt}</select></label>`;
const rowLine=(a,b)=>`<div class="record"><span>${a}</span><b>${b}</b></div>`;
const bar=(label,value,total=100,show=pct(value))=>`<div class="miniBar"><span>${esc(label)}</span><div><i style="width:${Math.max(0,Math.min(100,value/(total||1)*100))}%"></i></div><b>${show}</b></div>`;
const card=(title,body)=>`<div class="card"><h2>${title}</h2>${body}</div>`;
const table=(cols,data)=>`<div class="tablewrap"><table><thead><tr>${cols.map(t=>`<th>${t}</th>`).join('')}</tr></thead><tbody>${data.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')||`<tr><td colspan="${cols.length}">Нет записей по заданным условиям.</td></tr>`}</tbody></table></div>`;
let user,admin,readonly,owner,managed='',activeTable='clients',catalogFilter='all';
function initUser(u){
 user=u;admin=u.role==='admin';owner=u.role==='owner';readonly=u.role==='auditor';
 $('identity').textContent=u.login+' · '+roles[u.role];
 if(readonly){$('add').hidden=true;document.querySelector('.toolbar').hidden=true}
 if(owner)document.querySelector('[data-tab=manage]').hidden=true;
 $('leave').onclick=async()=>{await api('/api/logout',{});location.replace('/')};
}
function bind(id,action){
 if($(id))$(id).onclick=async()=>{try{await action()}catch(e){notify(e.message,true)}};
}
function modal(title,html,submit,handler){
 const dialog=$('editor');
 dialog.innerHTML=`<div class="split"><h2>${esc(title)}</h2>${btn('dismiss','×')}</div><form id="editForm">${html}<p id="editorError" class="error" hidden role="alert"></p>${submit?`<div class="actions"><button class="primary" type="submit">${submit}</button></div>`:''}</form>`;
 $('dismiss').onclick=()=>dialog.close();
 $('editForm').onsubmit=async e=>{
  e.preventDefault();if(!handler)return;
  const b=e.target.querySelector('button[type=submit]');b.disabled=true;
  try{await handler(Object.fromEntries(new FormData(e.target)));dialog.close()}
  catch(err){$('editorError').hidden=false;$('editorError').textContent=err.message}
  finally{b.disabled=false}
 };
 if(!dialog.open)dialog.showModal();
}
async function openSection(k){
 try{
  $(k).innerHTML='<p>Загрузка…</p>';
  if(k==='rows')await showRows();
  if(k==='catalog')await catalog();
  if(k==='eco')await eco();
  if(k==='manage')await manage();
 }catch(e){$(k).innerHTML='<div class="notice error">'+esc(e.message)+'</div>'}
}
function paging(id,arr,draw,pageSize=50){
 let n=0;
 function update(){
  const pages=Math.max(1,Math.ceil(arr.length/pageSize));
  $(id).innerHTML=draw(arr.slice(n*pageSize,(n+1)*pageSize))+`<div class="page"><span>Записей: ${fmt(arr.length)} · Страница ${n+1} из ${pages}</span><div class="actions">${n>0?btn(id+'prev','Назад'):''}${n+1<pages?btn(id+'next','Далее'):''}</div></div>`;
  bind(id+'prev',()=>{n--;update()});bind(id+'next',()=>{n++;update()});
 }
 update();
}
async function showRows(){
 const data=await api('/api/bundle?id='+current.id);
 const schema=await api('/api/schema');
 const view=$('rows');
 view.innerHTML=`<div class="subnav">${Object.keys(names).map(k=>btn('select'+k,names[k]+' · '+data[k].length)).join('')}</div>
 <div class="card"><div class="split"><h2>Записи снимка №${current.snapshot_id}</h2>${readonly?'':btn('createRow','＋ Добавить строку',true)}</div>
 <p>${readonly?'Режим просмотра.':'Изменения создают новый снимок с повторной проверкой. Предыдущий остаётся в истории.'}</p>
 <div class="filters"><input type="search" id="rSearch" placeholder="Поиск по всем полям"><select id="rSort" aria-label="Сортировка"></select>${btn('reverse','По возрастанию ↑')}</div><div id="rList"></div></div>`;
 let desc=false;
 function draw(){
  const t=activeTable,cols=schema[t],q=$('rSearch').value.toLowerCase(),sort=$('rSort').value;
  const arr=data[t].map((r,i)=>({r,i})).filter(x=>Object.values(x.r).join(' ').toLowerCase().includes(q));
  arr.sort((a,b)=>(desc?-1:1)*(sort?String(a.r[sort]).localeCompare(String(b.r[sort]),'ru',{numeric:true}):a.i-b.i));
  paging('rList',arr,list=>table(['№',...cols,...(readonly?[]:['Действия'])],list.map(({i,r})=>[i+1,...cols.map(k=>esc(r[k])||'—'),...(readonly?[]:[`<button data-edit="${i}">Изменить</button> <button data-remove="${i}">Удалить</button>`])])));
 }
 function select(t){
  activeTable=t;
  for(const k of Object.keys(names))$('select'+k).classList.toggle('on',k===t);
  $('rSort').innerHTML='<option value="">По номеру строки</option>'+choices(schema[t]);
  $('rSearch').value='';draw()
 }
 for(const k of Object.keys(names))bind('select'+k,()=>select(k));
 $('rSearch').oninput=$('rSort').onchange=draw;
 bind('reverse',()=>{desc=!desc;$('reverse').textContent=desc?'По убыванию ↓':'По возрастанию ↑';draw()});
 function edit(action,pos){
  const t=activeTable,r=data[t][pos]||{};
  modal(({add:'Новая строка',change:'Изменение строки',remove:'Удаление строки'})[action]+' · '+names[t],
   action==='remove'?`<p>Исключить строку №${pos+1} из новой редакции снимка?</p>`:`<div class="fields">${schema[t].map(k=>field(k,k,r[k]||'','text','maxlength="500"')).join('')}</div>`,
   action==='remove'?'Исключить и проверить':'Сохранить и проверить',async row=>{
    const v=await api('/api/edit-row',{action,id:current.id,table:t,pos,row,confirm:true});
    render(v);tab('overview');notify('Сохранён новый снимок №'+v.snapshot_id);
   });
 }
 bind('createRow',()=>edit('add',data[activeTable].length));
 $('rList').onclick=e=>{const x=e.target.dataset;if(x.edit!=null)edit('change',+x.edit);if(x.remove!=null)edit('remove',+x.remove)};
 select(activeTable);
}
function fileBase64(f){
 return new Promise((resolve,reject)=>{
  const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('Не удалось прочитать файл.'));reader.readAsDataURL(f);
 });
}
function uploadFiles(){
 modal('Инвентаризация файлов',`<p>Загрузите файлы или выберите папку. Исходники на диске не меняются. До 80 файлов, по 8 МиБ каждый и до 11 МиБ суммарно.</p>
 <div class="fields"><label>Файлы<input type="file" id="single" multiple></label><label>Папка<input type="file" id="folder" webkitdirectory multiple></label>
 ${field('dept','Подразделение','Страхование','text','required maxlength="120"')}${pick('Категория','category',choices(categories))}</div>
 <p class="hint">Владелец — текущий пользователь. Дата создания объекта и первое обращение фиксируются при загрузке, дата изменения берётся из файла. Используйте обезличенные данные.</p>`,'Добавить в каталог',async v=>{
  const list=[...$('single').files,...$('folder').files];
  if(!list.length||list.length>80||list.some(f=>f.size>8*1024**2)||list.reduce((s,f)=>s+f.size,0)>11*1024**2)throw Error('Проверьте количество и объём выбранных файлов.');
  const files=await Promise.all(list.map(async f=>({name:f.webkitRelativePath||f.name,modified:new Date(f.lastModified).toISOString(),data:await fileBase64(f)})));
  await api('/api/upload',{...v,files});catalogFilter='all';await catalog();notify('Добавлено объектов: '+files.length);
 });
}
async function catalog(){
 const items=await api('/api/catalog');
 const view=$('catalog');
 const types=[...new Set(items.map(x=>x.kind))];
 view.innerHTML=`<div class="card"><div class="split"><h2>Каталог файлов · ${items.length}</h2><div class="actions">${btn('toEco','Экологичность')+(admin?btn('scanFolder','Сканировать inbox'):'')}${readonly?'':btn('newFile','＋ Файлы или папка',true)}</div></div>
 <p class="hint">Нажмите на имя файла для просмотра метаданных и действий. Архив хранится в приложении и входит в общий объём.</p>
 <div class="subnav">${Object.entries({all:'Все',active:'В работе',archive:'Архив',duplicate:'Дубликаты',version:'Версии',dark:'Без обращений',candidate:'Кандидаты',request:'Заявки'}).map(([k,v])=>btn('filter'+k,v+' · '+items.filter(x=>match(x,k)).length)).join('')}</div>
 <div class="filters"><label>Поиск<input type="search" id="findFile" placeholder="Имя, хеш, отдел, владелец"></label><label>Тип<select id="fileType"><option value="">Все</option>${choices(types)}</select></label>
 <label>От, байт<input id="minSize" type="number" min="0"></label><label>До, байт<input id="maxSize" type="number" min="0"></label>
 <label>Обращение до<input type="date" id="lastAccess"></label><label>Сортировка<select id="sortFile">${options({id:'По номеру',name:'По имени',size:'По объёму',accessed:'По обращению',modified:'По изменению',age:'По возрасту',idle:'По простою'})}</select></label>${btn('fileDir','↑')}${btn('clearFiles','Сбросить')}</div><div id="fileList"></div></div>`;
 function match(x,k){return k==='all'||x.state===k||!!x[k]}
 let dir=1;
 function draw(){
  const q=$('findFile').value.toLowerCase(),kind=$('fileType').value,end=$('lastAccess').value,sort=$('sortFile').value;
  const list=items.filter(x=>match(x,catalogFilter)&&[x.name,x.sha,x.dept,x.owner,x.category].join(' ').toLowerCase().includes(q)&&(!kind||x.kind===kind)&&x.size>=+$('minSize').value&&(!$('maxSize').value||x.size<=+$('maxSize').value)&&(!end||x.accessed.slice(0,10)<=end));
  list.sort((a,b)=>dir*String(a[sort]).localeCompare(String(b[sort]),'ru',{numeric:true}));
  document.querySelectorAll('#catalog .subnav button').forEach(b=>b.classList.toggle('on',b.id==='filter'+catalogFilter));
  paging('fileList',list,part=>table(['Объект','Владелец / отдел','Категория','Объём','Обращение','Состояние','Признаки'],part.map(x=>[
   `<button data-file="${x.id}">${esc(x.name)}</button><br><span class="hint">№${x.id} · ${esc(x.kind)}</span>`,esc(x.owner)+'<br>'+esc(x.dept),esc(x.category),bytes(x.size),dateTime(x.accessed).split(',')[0],x.state==='archive'?'Архив':'В работе',
   [x.duplicate?'Дубль №'+x.duplicate+(x.confirmed?' ✓':''):'',x.version?'Версия':'',x.dark?'Без обращений':'',x.expired?'Истёк срок':'',x.request==='archive'?'Заявка в архив':x.request==='delete'?'Заявка на удаление':''].filter(Boolean).join(' · ')||'—'
  ])));
 }
 document.querySelectorAll('#catalog .subnav button').forEach(b=>b.onclick=()=>{catalogFilter=b.id.slice(6);draw()});
 document.querySelectorAll('#catalog .filters input,#catalog .filters select').forEach(i=>i.oninput=draw);
 bind('scanFolder',scanFolder);bind('newFile',uploadFiles);bind('fileDir',()=>{dir*=-1;$('fileDir').textContent=dir===1?'↑':'↓';draw()});
 bind('clearFiles',()=>{catalogFilter='all';return catalog()});bind('toEco',()=>tab('eco'));
 $('fileList').onclick=e=>{if(e.target.dataset.file)fileDialog(items.find(x=>x.id===+e.target.dataset.file))};
 draw();
}
function fileDialog(x){
 const ops=[];
 if(!readonly){
  ops.push(['update','Изменить']);
  if(!owner&&x.duplicate&&!x.confirmed)ops.push(['confirm','Подтвердить дубль']);
  if(x.request)ops.push(['cancel','Снять заявку']);
  if(admin){
   if(x.state==='archive')ops.push(['return','Вернуть'],['delete','Удалить']);
   else ops.push(['archive','В архив']);
  }else if(!x.request){
   if(x.state==='active')ops.push(['ask-archive','Запросить архивирование']);
   ops.push(['ask-delete','Запросить удаление']);
  }
 }
 modal('Объект №'+x.id,`<div class="details"><h3>${esc(x.name)}</h3>
 ${rowLine('Размер',fmt(x.size)+' байт')}${rowLine('Владелец',esc(x.owner))}${rowLine('Создание в каталоге',dateTime(x.created))}${rowLine('Изменение файла',dateTime(x.modified))}${rowLine('Последнее обращение',dateTime(x.accessed))}${rowLine('Сжатие zlib',bytes(x.packed))}
 <p>SHA-256<br><code>${x.sha}</code></p>${x.candidate?'<p>Кандидат на проверку. Потенциальное высвобождение после удаления: '+bytes(x.size)+'.</p>':''}</div>
 <div class="actions"><a class="btn" href="/api/download?id=${x.id}">Скачать</a>${ops.map(([a,t])=>btn('action'+a,t)).join('')}</div>`);
 for(const [a,title] of ops)bind('action'+a,()=>{
  const edit=a==='update',del=a==='delete';
  const content=edit?`<div class="fields">${field('name','Имя',x.name,'text','required maxlength="300"')}${field('dept','Подразделение',x.dept,'text','required')}${pick('Категория','category',choices(categories,x.category))}</div>`:del?`<p>Удалить «${esc(x.name)}» из каталога? Исходный файл, снимки аудитов и резервные копии останутся. Для подтверждения введите ${x.id}.</p>${field('confirm','Номер объекта','','text','required')}`:`<p>${title} · ${esc(x.name)}?</p>`;
  modal(title,content,edit?'Сохранить':'Подтвердить',async v=>{
   await api(edit?'/api/update':'/api/object',{id:x.id,action:a,...v});await catalog();notify('Изменения сохранены.');
  })
 });
}

const money=n=>num(n,9)+' ₽';
const energy=n=>num(n,10)+' кВт·ч';
function trend(list,key){
 const a=list.slice(-9),max=Math.max(1,...a.map(x=>x[key]||0));
 return `<div class="trend">${a.map(x=>`<div title="${esc(dateTime(x.ts))}"><span>${key==='size'?bytes(x.size):num(x.score)}</span><div class="tower"><i style="height:${100*(x[key]||0)/max}%"></i></div><small>№${x.run}</small></div>`).join('')}</div>`;
}
function settings(m){
 const s=m.settings;
 modal('Параметры экологичности',`<p>Учебные значения можно заменить тарифами организации. Для объёма используется десятичная система единиц.</p>
 <div class="fields">${field('price','₽ за ГБ в месяц',s.price,'number','step="any" min="0.000001" required')}
 ${field('energy','кВт·ч за ГБ в месяц',s.energy,'number','step="any" min="0.000001" required')}
 ${field('days','Без обращений, дней',s.days,'number','min="1" required')}
 ${field('budget','Бюджет хранения, МБ',s.budget,'number','min="0.000001" step="any" required')}
 <h3 class="wide">Срок до архива, дней с регистрации объекта</h3>
 ${categories.map((k,i)=>field('ret'+i,k,s.retention[k],'number','required min="1" max="36500"')).join('')}</div>
 <p class="hint">При сокращении срока старые объекты автоматически перейдут в архив. Удаление выполняется отдельно администратором.</p>`,'Применить',async v=>{
  v.retention=Object.fromEntries(categories.map((k,i)=>[k,v['ret'+i]]));
  await api('/api/settings',v);await eco();notify('Условия применены. Замер сохранён.');
 });
}
async function eco(){
 const m=await api('/api/eco?id='+current.id),s=m.settings;
 const prev=m.series.at(-2);
 const diff=prev==null?null:m.total.size-prev.size;
 const growth=diff==null?'Недостаточно замеров для сравнения':(diff>0?'+':diff<0?'−':'')+bytes(Math.abs(diff))+' с предыдущего замера';
 const share=n=>m.total.size?pct(100*n/m.total.size):'—';
 const groups=g=>Object.entries(g).sort((a,b)=>b[1]-a[1]).map(([k,v])=>bar(k,v,m.total.size,bytes(v))).join('')||'<p>Каталог пуст.</p>';
 const kpi=(title,v,sub)=>`<div class="kpi"><small>${title}</small><div class="big">${v}</div><span class="hint">${sub}</span></div>`;
 const cause=['Объём · 15 %','Уникальные байты · 25 %','Актуальность · 20 %','Качество · 40 %'];
 const costs=[['Весь каталог',m.total],['Дубликаты',m.duplicates],['Без обращений',m.dark],['Объединение без повторов',m.overlap]];
 $('eco').innerHTML=`<div class="split"><div><h1>Экологичность данных</h1><p class="hint">${owner?'Мои файлы':'Каталог организации'} · качество по аудиту №${m.run} · ${dateTime(m.ts)}</p></div>
 <div class="actions"><a class="btn" href="/api/eco-report?id=${m.run}">Отчёт JSON</a>${admin||user.role==='steward'?btn('tune','Параметры')+btn('measure','Сохранить замер',true):''}</div></div>
 <div class="summary"><div class="grid">${kpi('Индекс экологичности',pct(m.score),'Токсичность: '+pct(m.toxicity))+kpi('Объём файлов',bytes(m.total.size),'Лимит модели '+num(s.budget)+' МБ')+kpi('Объекты',m.objects,'В архиве: '+m.archived+' · Пользователей: '+m.users)+kpi('На проверку',bytes(m.candidates.size),'Дубли, простой или срок хранения')}</div></div>
 <div class="pair"><div><h2>Состав индекса</h2>${m.parts?m.parts.map((v,i)=>bar(cause[i],v)).join(''):'<p>Добавьте непустые файлы в каталог и выберите аудит с рассчитанным индексом качества.</p>'}
 <details><summary>Как рассчитывается индекс</summary><p>Токсичность в модели равна 100 % минус индекс. Объём получает 100 % до лимита, далее — отношение лимита к объёму. Уникальность — доля байтов без повторных копий по SHA-256. Актуальность — доля байтов без простоя и истёкшего срока. Качество берётся из выбранного аудита. Веса учебные. Наибольший вес у качества из-за риска неверных выплат.</p></details></div>
 <div><h2>План проверки</h2><p>${m.ndup?'Повторных копий: '+m.ndup+'. После проверки и удаления только дублей можно освободить '+bytes(m.duplicates.size)+' и сэкономить '+money(m.duplicates.rub)+' в месяц. Прогноз индекса при том же аудите — '+pct(m.projected)+'.':'Повторных копий нет.'}</p>
 <p>Проверьте объекты без обращений за ${num(s.days)} дн. (${m.ndark}) и объекты с истёкшим сроком (${m.nexpired}). Перемещение в архив само по себе объём не уменьшает.</p>
 <div class="actions">${btn('candidates','Открыть кандидатов')+btn('qualityProblems','Проверить нарушения')}</div></div></div>
 <div class="pair"><div><h2>Стоимость и энергия за месяц</h2>
 ${table(['Состав','Объём','Стоимость','Энергия'],costs.map(([k,x])=>[k,bytes(x.size),money(x.rub),energy(x.kwh)]))}
 <p class="hint">За 1 ГБ в месяц — ${num(s.price,8)} ₽ и ${num(s.energy,8)} кВт·ч. Расчётная модель для файлов каталога, включая архив. База и служебные копии приложения в объём не входят.</p></div>
 <div><h2>Использование хранилища</h2>
 ${rowLine('Доля байтов полных дублей',share(m.duplicates.size))+rowLine('Резервные и производные',pct(m.copies))+rowLine('Из них резервные / производные',share(m.bycat['Резервные']||0)+' / '+share(m.bycat['Производные']||0))+rowLine('Объекты в группах версий',m.versions)+rowLine('Сжатие исходного объёма (zlib)',m.compression==null?'—':num(m.compression)+' ×')+rowLine('Средний / максимальный возраст',num(m.avg)+' / '+m.oldest+' дн.')+rowLine('Без обращений / срок истёк, по объёму',share(m.dark.size)+' / '+share(m.expired.size))}</div></div>
 <div class="pair"><div><h2>Объём по категориям</h2>${groups(m.bycat)}<h3>Типы файлов</h3>${groups(m.bytype)}</div>
 <div><h2>Подразделения</h2>${groups(m.bydept)}<h3>Доля строк по аудиту №${m.run}</h3>
 ${rowLine('Пропуски обязательных полей',pct(m.missing))+rowLine('Нарушена хотя бы одна проверка',pct(m.failed))+rowLine('Противоречия и ошибки связей',pct(m.conflicts))+rowLine('Аномальные значения',pct(m.invalid))}
 <span class="hint">База расчёта — клиенты, договоры и убытки. Реестр выплат служит для сверки.</span></div></div>
 ${m.series.length?`<div class="pair"><div><h2>Индекс по замерам, %</h2>${trend(m.series,'score')}</div><div><h2>Динамика объёма</h2><span class="hint">${growth}</span>${trend(m.series,'size')}</div></div><p class="hint">Последние 9 замеров по времени для всего каталога и последнего на момент замера аудита. Под столбцами указан номер аудита, при наведении — время.</p>`:''}
 <div class="card"><h2>Правила хранения</h2><p>${categories.map(k=>k+' — '+s.retention[k]+' дн.').join(' · ')}</p><p class="hint">Автоматический архив по возрасту объекта. Для удаления из архива требуется подтверждение администратора.</p></div>`;
 bind('tune',()=>settings(m));
 bind('candidates',()=>{catalogFilter='candidate';tab('catalog')});
 bind('qualityProblems',()=>{setFilters();tab('issues')});
 bind('measure',async()=>{await api('/api/measure',{});await eco();notify('Сохранён замер по последнему аудиту организации.')});
}
async function manage(k=managed|| (admin?'backups':'journal')){
 managed=k;
 const sections=admin?{backups:'Резервные копии',users:'Пользователи',journal:'Журнал'}:{journal:'Журнал'};
 $('manage').innerHTML=`<div class="subnav">${Object.entries(sections).map(([v,t])=>btn('manage'+v,t)).join('')}</div><div class="card" id="adminPanel"></div>`;
 for(const v of Object.keys(sections))bind('manage'+v,()=>manage(v));
 $('manage'+k).classList.add('on');
 const list=await api('/api/'+k);
 if(managed!==k)return;
 const panel=$('adminPanel');
 if(k==='users'){
  panel.innerHTML=`<h2>Управление ролями</h2><p>Новые пользователи регистрируются на странице входа. Изменение роли завершает их текущие сеансы.</p>`+table(['Логин','Дата регистрации','Роль','Действие'],list.map((x,i)=>[esc(x.login),dateTime(x.created),roles[x.role],x.login===user.login?'Текущая учётная запись':btn('role'+i,'Назначить роль')]));
  list.forEach((x,i)=>bind('role'+i,()=>modal('Роль пользователя '+x.login,pick('Права','role',options(roles,x.role))+'<p>Владелец видит свои записи. Специалист ведёт каталог и проверки. Аудитор читает данные и отчёты. Администратор управляет всеми функциями.</p>','Применить',async v=>{
   await api('/api/role',{login:x.login,role:v.role});await manage(k)
  })));
 }else if(k==='journal'){
  panel.innerHTML='<div class="split"><h2>Журнал действий</h2><input id="jSearch" type="search" placeholder="Логин или действие"></div><p class="hint">Последние 1 000 событий</p><div id="events"></div>';
  $('jSearch').oninput=()=>paging('events',list.filter(x=>Object.values(x).join(' ').toLowerCase().includes($('jSearch').value.toLowerCase())),a=>table(['Время','Пользователь','Событие','Описание'],a.map(x=>[dateTime(x.ts),esc(x.actor),esc(x.event),esc(x.detail)])));
  $('jSearch').oninput();
 }else{
  panel.innerHTML=`<div class="split"><h2>Резервные копии</h2><div class="actions">${btn('full','Полная копия',true)+btn('inc','Инкрементальная')}</div></div>
  <p>Полная копия содержит снимок базы. Инкрементальная хранит изменения с предыдущей копии. Для восстановления нужна вся цепочка и ключ local.key.</p>
  <p class="hint">Каталог data/backups. Перед восстановлением создаётся страховочная копия. Текущие роли, пароли и журнал сохраняются.</p>`+table(['Дата','Тип','Размер','SHA-256 восстановленной базы','Действия'],list.map((x,i)=>x.broken?[esc(x.id),'Повреждена','—','Проверка не пройдена','—']:[dateTime(x.date),x.base?'Инкрементальная':'Полная',bytes(x.size),`<details><summary>${x.hash.slice(0,14)}…</summary><code>${x.hash}</code></details>`,`<div class="actions">${btn('check'+i,'Проверить')+btn('restore'+i,'Восстановить')}</div>`]));
  $('inc').disabled=!list.length;
  for(const kind of ['full','inc'])bind(kind,async()=>{
   $(kind).disabled=true;
   try{const r=await api('/api/backup',{kind});await manage(k);notify(r.message)}finally{if($(kind))$(kind).disabled=false}
  });
  list.forEach((x,i)=>{
   bind('check'+i,async()=>notify((await api('/api/check',{key:x.id})).message));
   bind('restore'+i,()=>modal('Восстановить данные',`<p>Каталог, настройки и аудиты будут заменены состоянием от ${dateTime(x.date)}. Все сеансы завершатся. Для подтверждения введите ВОССТАНОВИТЬ.</p>${field('confirm','Подтверждение','','text','required')}`,'Восстановить',async v=>{
    await api('/api/restore',{key:x.id,confirm:v.confirm});location.replace('/');
   }));
  });
 }
}

function scanFolder(){
 modal('Инвентаризация папки inbox',`<p>Создайте папку inbox рядом с app.py. Скопируйте туда только учебные файлы. Сервис прочитает до 80 файлов без вложенных папок. Исходные файлы останутся на диске.</p>
 <div class="fields">${field('dept','Подразделение','Страхование','text','required')}${pick('Категория','category',choices(categories))}</div><p class="hint">Используются даты изменения и последнего доступа файловой системы до чтения. Если время создания недоступно, учитывается регистрация. Владельцем записи будет текущий администратор. Файлы с тем же именем и хешем пропускаются.</p>`,'Сканировать',async v=>{
  const result=await api('/api/scan',v);catalogFilter='all';await catalog();notify(result.message);
 });
}

