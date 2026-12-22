const el=id=>document.getElementById(id);
let setup=false,register=false;
function display(){
 el('title').textContent=setup?'Первый запуск':register?'Регистрация':'Вход в систему';
 el('info').textContent=setup?'Создайте администратора. Логин от 3 символов, пароль от 10. Для учебных примеров используйте вымышленные данные.':register?'Новая учётная запись получит роль владельца. Логин от 3 символов, пароль от 10.':'Введите данные своей учётной записи.';
 el('submitBtn').textContent=setup?'Создать администратора':register?'Зарегистрироваться':'Войти';
 el('toggle').hidden=setup;
 el('toggle').textContent=register?'Уже есть учётная запись':'Создать учётную запись';
 el('auth').elements.password.autocomplete=register?'new-password':'current-password';
 el('error').hidden=true;
 el('submitBtn').disabled=false;
}
el('toggle').onclick=()=>{register=!register;display()};
function error(e){el('error').hidden=false;el('error').textContent=e.message}
fetch('/api/session').then(r=>r.json()).then(s=>{setup=register=s.setup;display()}).catch(error);
el('auth').onsubmit=async e=>{
 e.preventDefault();
 el('submitBtn').disabled=true;
 try{
  const data=Object.fromEntries(new FormData(e.target));data.setup=setup;
  const r=await fetch('/api/'+(register?'register':'login'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  if(!r.ok)throw Error((await r.json()).error);
  location.replace('/');
 }catch(e){error(e);el('submitBtn').disabled=false}
};
