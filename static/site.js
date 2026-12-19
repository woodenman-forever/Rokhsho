const $=id=>document.getElementById(id),all=s=>[...document.querySelectorAll(s)],params=new URLSearchParams(location.search),screenID=document.body.dataset.screen;
function note(s){let n=document.createElement('div');n.className='note';n.textContent=s;document.body.append(n);setTimeout(()=>n.remove(),4800)}
async function send(url,values){
 let data=new FormData($('logout'));for(let [key,value] of Object.entries(values)){for(let v of [].concat(value))data.append(key,v)}
 let r=await fetch(url,{method:'POST',headers:{'X-Requested-With':'fetch'},body:data});
 let body=await r.json().catch(()=>({}));if(!r.ok)throw Error(body.error||'درخواست پذیرفته نشد. اطلاعات را بررسی کنید.');return body
}
window.addEventListener('unhandledrejection',e=>note(e.reason.message))
if($('mobile-menu'))$('mobile-menu').onclick=()=>$('mobile-menu').setAttribute('aria-expanded',String($('main-nav').classList.toggle('open')));
if($('menu'))$('menu').onclick=()=>$('menu').nextElementSibling.classList.toggle('hidden');
all('[data-action]').forEach(b=>{
 if(!b.dataset.game){b.disabled=true;b.title='ابتدا بازی را ذخیره کنید';return}
 b.onclick=async()=>{
 const {action,game}=b.dataset;b.disabled=true;
 try{
 let res=await send('/game/'+game,{action});
 if(['public','private'].includes(action))return location.reload();
 all('[data-action="'+action+'"][data-game="'+game+'"]').forEach(a=>{
 a.setAttribute('aria-pressed',String(res.on));
 if(action==='star')a.lastElementChild.textContent=res.stars;
 if(a.id==='bookmark')a.lastElementChild.textContent=res.on?'حذف نشان':'افزودن به آرشیو'
 })
 }finally{b.disabled=false}
 }
})
all('[data-vote]').forEach(b=>b.onclick=async()=>{b.lastElementChild.textContent=(await send('/vote/'+b.dataset.vote,{})).votes})
if($('user-comment-form')?.dataset.public==='0')all('#user-comment-form input,#user-comment-form button').forEach(t=>t.disabled=true)
function query(key,value){
 params.delete('before');params.delete('offset');params.set(key,value);location.search=params.toString()
}
all('[data-filter]').forEach(b=>{
 let key=b.dataset.filter,val=params.get(key)??({sort:'new',mode:''}[key]??'all');
 if(b.tagName==='SELECT'){b.value=val;b.onchange=()=>query(key,b.value);return}
 b.setAttribute('aria-selected',String(val===b.dataset.value));b.onclick=()=>query(key,b.dataset.value)
})
all('#game-search,#explore-search').forEach(i=>{i.onkeydown=e=>{if(e.key==='Enter')query('q',i.value)};i.onsearch=()=>query('q',i.value)})
if($('games-table')){
 let boxes=all('#games-table input');$('select-all-games').onchange=e=>boxes.forEach(b=>b.checked=e.target.checked);
 for(let action of ['private','public'])$('bulk-'+action+'-btn').onclick=async()=>{
 let ids=boxes.filter(b=>b.checked).map(b=>b.value);if(!ids.length)return note('بازی مورد نظر را انتخاب کنید.');
 await send('/bulk',{ids,action});location.reload()
 }
}
if($('sync-games'))$('sync-games').onclick=async function(){
 this.disabled=true;
 try{
  const {busy}=await send('/settings',{action:'sync',index:0});
  if(busy)location.reload();
  else note('برای بررسی دوباره یک دقیقه فاصله لازم است.');
 }finally{this.disabled=false}
};
async function loadEvents(){
 const title=$('event-poster-title'),subtitle=$('event-poster-subtitle');
 const list=document.querySelector('[data-slot="tournaments-list"]');
 const buttons=[$('poster-prev'),$('poster-next')];
 buttons.forEach(b=>{if(b)b.disabled=true});
 try{
  const response=await fetch('/api/major-events');
  if(!response.ok)throw Error();
  const {events,stale}=await response.json();
  if(!events.length){
   subtitle.textContent=list.textContent=stale?'ارتباط با Lichess برقرار نشد.':'فعلاً مسابقهٔ شاخصی نداریم.';
   return;
  }
  function link(e,label){
   let a=document.createElement('a');
   a.href=e.url;a.dir='auto';a.textContent=label;a.target='_blank';a.rel='noopener noreferrer';
   return a;
  }
  let j=0;
  function show(){
   let e=events[j];
   title.replaceChildren(link(e,e.name));
   subtitle.textContent=[stale?'آخرین اطلاعات ذخیره‌شده':e.status,e.date,e.speed].filter(Boolean).join(' · ');
  }
  show();
  list.replaceChildren(...events.slice(0,4).map(e=>link(e,e.name+' · '+(stale?e.date:e.status))));
  buttons.forEach((b,n)=>{
   if(!b)return;
   b.disabled=events.length<2;b.removeAttribute('aria-disabled');b.removeAttribute('title');
   b.onclick=()=>{j=(j+(n?1:-1)+events.length)%events.length;show()};
  });
 }catch{subtitle.textContent=list.textContent='ارتباط با سرویس مسابقات برقرار نشد.'}
}
if($('event-poster-title'))loadEvents();
all('button[data-status]').forEach(b=>b.onclick=()=>{
 let count=0;all('article[data-status]').forEach(a=>{let yes=b.dataset.status==='all'||b.dataset.status===a.dataset.status;a.hidden=!yes;if(yes)count++});
 $('tourney-count-text').textContent=count+' رویداد';all('button[data-status]').forEach(a=>a.setAttribute('aria-selected',String(a===b)))
})
if($('chess-accounts-list')){
 const list=$('chess-accounts-list'),ids=list.dataset.ids.split(',');
 const hide=(t,yes)=>t.classList.toggle('hidden',yes);
 all('span[data-active]').forEach(t=>hide(t,t.dataset.active!=='yes'));
 all('[data-setting]').forEach(t=>{
 let {setting:action,index}=t.dataset,exists=!!ids[index];
 if(action==='connect'){
 hide(t.parentElement,exists);hide(document.querySelector('[data-connected="'+index+'"]'),!exists)
 }else if(action!=='sync'){
 hide(t,!exists||action==='activate'&&ids[index]===list.dataset.account);
 if(exists)hide(t.parentElement,false)
 }
 t.onclick=async()=>{let account=document.querySelector('input[data-slot="'+index+'"]')?.value||'';
 let status=await send('/settings',{action,index,account});if(action==='sync'&&!status.busy){note('داده‌های حساب در حافظهٔ موقت هستند. همگام‌سازی دوباره کمی بعد انجام می‌شود.');return}location.reload()}
 })
 $('main-account').onclick=async()=>{let account=prompt('شناسهٔ اول Chess.com',ids[0]);if(account){await send('/settings',{action:'connect',index:0,account});location.reload()}}
 $('avatar-btn').onclick=async()=>{let next='NBRQKP'[('NBRQKP'.indexOf($('portrait').src.slice(-1))+1)%6];await send('/settings',{action:'piece',piece:next});$('portrait').src='/piece/'+next}
 all('[data-current]').forEach(t=>t.value=t.dataset.current);
 for(let id of ['engine-depth','board-theme'])$(id).onchange=async()=>{await send('/settings',{action:'board',theme:$('board-theme').value,depth:$('engine-depth').value});note('تنظیمات ذخیره شد.')}
 let v=$('profile-visible');v.checked=v.dataset.checked==='yes';v.onchange=()=>send('/settings',{action:'privacy',value:v.checked?1:0})
}
if($('next-clue-btn')){let j=0;$('next-clue-btn').onclick=()=>$('knight-clue-text').textContent=['اسب یک خانه از صفحه بیرون پرید!','برای بازگشت، خانه را بزنید.','نشانی صفحه را دوباره بررسی کنید.'][j++%3]}
if(document.body.dataset.sync==='1'&&['2','8','3'].includes(screenID)){
 let tries=0;const interval=setInterval(async()=>{
 if(++tries>75)return clearInterval(interval);
 let r=await fetch('/api/sync');if(!r.ok||r.redirected)return clearInterval(interval);
 if(!(await r.json()).busy){clearInterval(interval);if(!['2','8'].includes(screenID)||document.querySelector('input:focus'))note('بررسی حساب پایان یافت.');else location.reload()}
 },1800)
}
