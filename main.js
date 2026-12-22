
function drawCounts(counts){
 const pairs=Object.entries(counts), total=pairs.reduce((sum,[,n])=>sum+n,0);
 const colors=['#657258','#302d29','#a69b83','#d1c6b6'];
 let pos=0;
 const stops=pairs.map(([,n],i)=>{
   const start=pos;
   pos+=total?n/total*360:0;
   return colors[i]+' '+start+'deg '+pos+'deg';
 });
 const fill=total?'conic-gradient('+stops.join(',')+')':'#eee';
 $('counts').innerHTML=`<div class="ring" style="background:${fill}"><div><strong>${fmt(total)}</strong>Всего строк</div></div><div class="legend">${pairs.map(([k,n],i)=>`<div><i style="background:${colors[i]}"></i>${names[k]}<b>${fmt(n)}</b></div>`).join('')}</div>`;
}


const $=id=>document.getElementById(id);let current=null,page=0,busy=false;const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const pct=n=>n==null?'—':n.toFixed(2).replace('.',',')+'%';const fmt=n=>n.toLocaleString('ru-RU');const badge=s=>s==='НОРМА'?'good':s==='ВНИМАНИЕ'?'warn':'bad';const names={clients:'Клиенты',policies:'Договоры',claims:'Убытки',ledger:'Эталон выплат'};
async function api(url,body){let r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});if(r.status===401){location.reload();throw Error('Сеанс завершён.')}let v=await r.json();if(!r.ok)throw Error(v.error||'Ошибка запроса');return v}
function showNotice(msg,err=false){$('notice').hidden=!msg;$('notice').textContent=msg;$('notice').className='notice'+(err?' error':'')}
const dateRu=s=>s.split('-').reverse().join('.');
const signed=n=>(n>0?'+':'')+fmt(n);
let records=[],messageTimer;
function notify(msg,error=false){
 clearTimeout(messageTimer);
 showNotice(msg,error);
 if(!error)messageTimer=setTimeout(()=>showNotice(''),4000);
}
function params(importing=false){
 const n=Number($(importing?'importDays':'fresh').value);
 const as_of=$(importing?'importDate':'asOf').value;
 if(!Number.isInteger(n)||n<1||n>365||!as_of)throw Error('Укажите дату и срок от 1 до 365 дней.');
 return {as_of,freshness:n};
}
function tab(id){
 if(!current)return;
 showNotice('');
 document.querySelectorAll('.section').forEach(x=>x.classList.toggle('active',x.id===id));
 document.querySelectorAll('.tabs button').forEach(x=>{
  x.classList.toggle('active',x.dataset.tab===id);
  if(x.dataset.tab===id)x.setAttribute('aria-current','page');
  else x.removeAttribute('aria-current');
 });
 $('context').hidden=!['overview','issues','rows'].includes(id);
 if(['rows','catalog','eco','manage'].includes(id))openSection(id);
 if(id==='history')refreshHistory();
 if(id==='issues')renderIssues();
 window.scrollTo(0,0);
}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>tab(b.dataset.tab));
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
$('method').onclick=()=>$('help').showModal();
$('add').onclick=()=>{
 $('importDate').value=$('asOf').value;
 $('importDays').value=$('fresh').value;
 $('import').showModal();
 fileCount();
};
function fileCount(){
 const count=Object.keys(names).filter(k=>$('file-'+k)?.files.length).length;
 $('uploadNote').textContent='Выбрано файлов: '+count+' из 4';
 $('uploadNote').className='hint';
}
function setFilters(rule='',priority=''){
 $('ruleFilter').value=rule;
 $('severity').value=priority;
 $('search').value='';
 page=0;
}
$('goviolations').onclick=()=>{setFilters();tab('issues')};
$('gocritical').onclick=()=>{setFilters('','crit');tab('issues')};
$('clear').onclick=()=>{setFilters();renderIssues()};
$('failedOnly').onchange=renderRules;
function renderRules(){
 if(!current)return;
 const list=current.rules.filter(x=>!$('failedOnly').checked||x.failed);
 $('ruleCount').textContent='Правил: '+list.length+' из '+current.rules.length;
 $('rules').innerHTML=list.map(x=>`<tr data-failed="${x.failed}"><td><button title="Открыть нарушения по правилу ${x.id}" data-rule="${x.id}">${x.id} ↗</button></td><td>${esc(x.dimension)}</td><td>${esc(x.title)}</td><td>${fmt(x.checked)}</td><td>${fmt(x.failed)}</td><td>${pct(x.score)}</td><td><span class="status ${x.critical?'bad':'good'}">${x.critical?'Критический':'Обычный'}</span></td></tr>`).join('')||'<tr><td colspan="7">Правил с ошибками нет.</td></tr>';
 $('rules').querySelectorAll('button').forEach(b=>b.onclick=()=>{setFilters(b.dataset.rule);tab('issues')});
}
function render(r){
 current=r;
 $('runTitle').textContent='Аудит №'+r.id+' · '+r.label;
 $('runlabel').textContent='Снимок №'+r.snapshot_id+'   ·   Дата оценки '+dateRu(r.as_of)+'   ·   Актуальность '+r.freshness+' дн.';
 $('asOf').value=r.as_of;
 $('fresh').value=r.freshness;
 $('score').textContent=pct(r.score);
 $('status').textContent=r.status;
 $('status').className='status '+badge(r.status);
 $('violations').textContent=$('issueBadge').textContent=fmt(r.issues.length);
 $('critical').textContent=fmt(r.critical);
 $('affected').textContent=fmt(r.affected);
 $('totals').textContent='Всего: '+fmt(r.issues.length)+' · Критических: '+fmt(r.critical)+' · Затронуто строк: '+fmt(r.affected);
 const lowest=Math.min(...Object.values(r.metrics).filter(n=>n!=null));
 $('metrics').innerHTML=Object.entries(r.metrics).map(([k,v])=>`<div class="metric"><span>${esc(k)} <small class="muted">${Math.round(r.weights[k]*100)}%</small></span><div class="track"><div class="bar ${v===lowest&&v<95?'low':''}" style="width:${v??0}%"></div></div><span class="num">${pct(v)}</span></div>`).join('');
 drawCounts(r.counts);
 $('gate').className=badge(r.status);
 $('gate').textContent=r.status==='НОРМА'?'Данные прошли проверку и допущены к использованию.':r.status==='БЛОКИРОВКА'?(r.critical?'Допуск заблокирован из-за критических нарушений.':'Допуск заблокирован. Индекс ниже 90%.'):r.status==='ВНИМАНИЕ'?'Проверьте отклонения. Индекс ниже 95%.':'Для оценки не хватает строк в одной или нескольких таблицах.';
 $('failedOnly').checked=false;
 renderRules();
 $('ruleFilter').innerHTML='<option value="">Все правила</option>'+r.rules.map(x=>`<option value="${x.id}">${x.id} — ${esc(x.dimension)} (${fmt(x.failed)})</option>`).join('');
 setFilters();
 $('csvExport').href='/api/export?id='+r.id;
 $('csvExport').title='Скачать все нарушения выбранного аудита';
 $('jsonExport').href='/api/report?id='+r.id;
 $('rerun').disabled=false;
}
function renderIssues(){
 if(!current)return;
 const q=$('search').value.trim().toLowerCase(),rule=$('ruleFilter').value,sev=$('severity').value;
 const a=current.issues.filter(x=>(!rule||x.rule===rule)&&(!sev||x.critical===(sev==='crit'))&&(!q||[x.rule,x.key,x.table,names[x.table],x.description,x.action].join(' ').toLowerCase().includes(q)));
 const max=Math.max(0,Math.ceil(a.length/50)-1);
 page=Math.max(0,Math.min(page,max));
 $('issuesBody').innerHTML=a.slice(page*50,page*50+50).map(x=>`<tr><td>${x.rule}</td><td>${esc(names[x.table]||x.table)}<br><small class="muted">${esc(x.table)}</small></td><td>${x.row}</td><td>${esc(x.key||'—')}</td><td><span class="status ${x.critical?'bad':'good'}">${x.critical?'Критический':'Обычный'}</span></td><td>${esc(x.description)}</td><td>${esc(x.action)}</td></tr>`).join('')||'<tr><td colspan="7">'+(current.issues.length?'По этим условиям ничего не найдено. Измените фильтры или сбросьте их.':'В этом аудите нарушений нет.')+'</td></tr>';
 $('issueCount').textContent='Найдено: '+fmt(a.length)+(max?' · Страница '+(page+1)+' из '+(max+1):'');
 $('issueScroll').scrollTop=0;
 $('prev').disabled=page===0;
 $('next').disabled=page>=max;
 $('prev').hidden=$('next').hidden=!max;
 $('clear').disabled=!(q||rule||sev);
}
['search','ruleFilter','severity'].forEach(id=>$(id).oninput=()=>{page=0;renderIssues()});
$('prev').onclick=()=>{page--;renderIssues()};
$('next').onclick=()=>{page++;renderIssues()};
function compare(){
 const a=records.find(r=>r.id===Number($('before').value)),b=records.find(r=>r.id===Number($('after').value));
 if(!a||!b||a.id===b.id){
  $('delta').innerHTML='<p>'+(records.length<2?'Для сравнения нужен второй аудит. Запустите его на вкладке «Обзор».':'Выберите разные аудиты.')+'</p>';
  return;
 }
 const diff=a.score==null||b.score==null?'Нет оценки':signed(Math.round((b.score-a.score)*100)/100)+' п. п.';
 const item=(name,first,last,change)=>`<div><span class="hint">${name}</span><strong>${first} → ${last}</strong><small>${change}</small></div>`;
 $('delta').innerHTML=item('Индекс качества',pct(a.score),pct(b.score),diff)
  +item('Нарушения',fmt(a.issue_count),fmt(b.issue_count),signed(b.issue_count-a.issue_count))
  +item('Критические',fmt(a.critical),fmt(b.critical),signed(b.critical-a.critical))
  +item('Затронутые строки',fmt(a.affected),fmt(b.affected),signed(b.affected-a.affected));
 if(a.as_of!==b.as_of||a.freshness!==b.freshness)$('delta').innerHTML+='<p>Дата оценки или срок актуальности отличаются. Это может повлиять на результат.</p>';
}
$('before').onchange=$('after').onchange=compare;
$('swap').onclick=()=>{const v=$('before').value;$('before').value=$('after').value;$('after').value=v;compare()};
async function refreshHistory(){
 try{
  records=await api('/api/history');
  const options=records.map(x=>`<option value="${x.id}">№${x.id} · ${esc(x.label)} · ${dateRu(x.as_of)} · ${x.freshness} дн.</option>`).join('');
  $('before').innerHTML=$('after').innerHTML=options;
  $('before').value=String((records[1]||records[0])?.id);
  $('after').value=String(records[0]?.id);
  $('swap').disabled=records.length<2;
  compare();
  $('historyBody').innerHTML=records.map(x=>`<tr class="${current?.id===x.id?'selected':''}"><td><button data-id="${x.id}">№${x.id} ↗</button></td><td>${esc(x.label)} (#${x.snapshot_id})</td><td>${dateRu(x.as_of)}</td><td>${pct(x.score)}</td><td>${fmt(x.issue_count)}</td><td>${fmt(x.critical)}</td><td><span class="status ${badge(x.status)}">${esc(x.status)}</span></td><td>${esc(x.created_at.replace('T',' ').slice(0,19))}</td></tr>`).join('');
  $('historyBody').querySelectorAll('button').forEach(b=>b.onclick=async()=>{
   try{
    const result=await api('/api/audit?id='+b.dataset.id);
    render(result);tab('overview');
   }catch(e){notify(e.message,true)}
  });
 }catch(e){notify(e.message,true)}
}
async function run(path,make){
 if(busy)return;
 clearTimeout(messageTimer);
 busy=true;
 const buttons=['rerun','dirty','clean','upload','add'];
 buttons.forEach(id=>$(id).disabled=true);
 const importing=path==='/api/import';
 if(importing)$('uploadNote').textContent='Проверяем файлы…';
 else showNotice('Выполняется проверка…');
 try{
  const r=await api(path,await make());
  if(importing){
   $('import').close();
   Object.keys(names).forEach(k=>$('file-'+k).value='');
  }
  render(r);tab('overview');notify('Аудит №'+r.id+' сохранён.');
 }catch(e){
  if(importing&&$('import').open){$('uploadNote').textContent=e.message;$('uploadNote').className='error'}
  else notify(e.message,true);
 }finally{busy=false;buttons.forEach(id=>$(id).disabled=false)}
}
$('dirty').onclick=()=>run('/api/demo',()=>({...params(),dirty:true}));
$('clean').onclick=()=>run('/api/demo',()=>({...params(),dirty:false}));
$('rerun').disabled=true;
$('rerun').onclick=()=>run('/api/rerun',()=>({...params(),id:current.id}));
$('upload').onclick=()=>run('/api/import',async()=>{
 const files={},modified={};
 for(const k of Object.keys(names)){
  const f=$('file-'+k).files[0];
  if(!f)throw Error('Выберите файл '+k+'.csv.');
  files[k]=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer());
  modified[k]=new Date(f.lastModified).toISOString();
 }
 return {...params(true),label:$('label').value,files,modified};
});
(async()=>{
 try{
  const session=await api('/api/session');
  if(!session.user){location.reload();return}
  initUser(session.user);
  const schema=await api('/api/schema');
  $('filegrid').innerHTML=Object.entries(schema).map(([k,cols])=>`<div class="mini"><h3><label for="file-${k}">${names[k]} · ${k}.csv</label></h3><div class="hint" style="overflow-wrap:anywhere">${cols.join(', ')}</div><input id="file-${k}" type="file" accept=".csv,text/csv"><a href="/api/sample?table=${k}">Скачать пример CSV</a></div>`).join('');
  $('filegrid').onchange=fileCount;
  render(await api('/api/audit'));
  document.body.dataset.ready='true';
 }catch(e){notify(e.message,true)}
})();
