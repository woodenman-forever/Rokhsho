(()=>{
 const grid=$('chessboard'),free=!!$('moves-grid'),save=$('save'),entry=$('entry'),initial=grid.dataset,
 engine=initial.engine==='1',slider=$('engine-depth-slider')||$('fb-depth-slider'),toggle=document.querySelector('[data-engine-control][type=checkbox]'),
 depthLabel=$('engine-depth-label')||$('fb-depth-label'),badge=$('engine-depth-badge')||$('fb-depth-badge'),
 pvs=all('[data-pv]'),pair=$('pair')?.content.firstElementChild,branch=$('branch')?.content.firstElementChild,
 colors=({wood:['#eed5b7','#a47551'],gray:['#d3d6da','#747e8a']})[initial.theme]||['#ebecd0','#739552'];
 let start=initial.start,line=initial.line.split(' ').filter(Boolean),pos=0,state,selected='',flipped=false,drawing=false,from='',marks=[],arrows=[],timer,version=0,pending=false,branches=[],labels=[],thinking,history={},lastGood;
 let on=(id,fn)=>{if($(id))$(id).onclick=fn},text=(id,s)=>{if($(id))$(id).textContent=s};
 let remember=()=>({start,line:line.slice(),pos,branches:branches.slice(),labels:labels.slice()});
 function stop(){clearInterval(timer);timer=null;$('btn-play').firstElementChild.textContent='play_arrow'}
 function render(){
 grid.replaceChildren();let pieces=state.fen.split(' ')[0].replaceAll('/','').replace(/[1-8]/g,n=>' '.repeat(+n));
 for(let j=0;j<64;j++){
 let i=flipped?63-j:j,x=i%8,y=i>>3,sq='abcdefgh'[x]+(8-y),p=pieces[i],cell=document.createElement('button');
 cell.type='button';cell.title=sq;cell.setAttribute('aria-label',sq+' '+p);cell.style.backgroundColor=colors[(x+y)%2];
 if(p!==' ')cell.innerHTML=PIECE_SVG[(p===p.toUpperCase()?'w':'b')+p.toUpperCase()];
 for(let rank of [true,false])if(rank?j%8===0:j>=56){let a=document.createElement('small');a.textContent=sq[rank?1:0];a.className=rank?'rank':'';a.style.color=colors[1-(x+y)%2];cell.append(a)}
 cell.classList.toggle('mark',marks.includes(sq));cell.classList.toggle('sel',sq===(drawing?from:selected));
 if(selected&&state.legal.some(m=>m.startsWith(selected+sq)))cell.classList.add('target');
 cell.onclick=()=>{
 if(pending)return;
 if(drawing){
 if(!from)from=sq;
 else{let a=from===sq?marks:arrows,v=from===sq?sq:from+sq;a.includes(v)?a.splice(a.indexOf(v),1):a.push(v);from=''}
 render();return
 }
 let m=selected+sq;
 if(selected&&state.legal.some(a=>a.startsWith(m))){
 if(!state.legal.includes(m))m+=(prompt('q / r / b / n','q')||'q').toLowerCase();
 if(!state.legal.includes(m))return;
 if(line[pos]!==m)changeLine([m]);else {pos++;update()}
 }else{selected=state.legal.some(a=>a.startsWith(sq))?sq:'';render()}
 };
 grid.append(cell)
 }
 const overlay=$('coach-arrow-overlay');
 if(overlay){
 overlay.replaceChildren();let xy=s=>{let x=s.charCodeAt(0)-97,y=8-Number(s[1]);return flipped?[750-100*x,750-100*y]:[50+100*x,50+100*y]};
 for(let arrow of arrows){
 let [x,y]=xy(arrow),[a,b]=xy(arrow.slice(2)),angle=Math.atan2(b-y,a-x)*180/Math.PI;
 let path=document.createElementNS('http://www.w3.org/2000/svg','path');
 path.setAttribute('d','M0 -9 H'+(Math.hypot(a-x,b-y)-36)+' v-17 l38 26 -38 26 v-17 H0Z');path.setAttribute('fill','#f39922cf');path.setAttribute('transform','translate('+x+' '+y+') rotate('+angle+')');overlay.append(path)
 }}
 }
 function changeLine(moves){
 if(line.length>pos)branches.push({line:line.slice(),at:pos,labels:labels.slice()});
 line=[...line.slice(0,pos),...moves];labels=labels.slice(0,pos);pos++;update()
 }
 function showPly(container){
 const current=container.querySelector('.current');
 if(!current){container.scrollTop=0;return}
 const pane=container.getBoundingClientRect(),row=(free?current:current.parentElement).getBoundingClientRect();
 const gap=6;
 if(row.top<pane.top+gap)container.scrollTop+=row.top-pane.top-gap;
 else if(row.bottom>pane.bottom-gap)container.scrollTop+=row.bottom-pane.bottom+gap;
 }
 function tree(){
 const container=$('tree')||$('moves-grid');container.replaceChildren();container.classList.remove('hidden');
 $('moves-empty-state')?.classList.toggle('hidden',!!line.length);
 text('moves-count-label',line.length+' نیم‌حرکت');text('coach-move-badge','حرکت '+(Math.floor(pos/2)+1));
 text('turn-status-text',state.result||(state.fen.split(' ')[1]==='w'?'نوبت سفید':'نوبت سیاه'));
 text('coach-key-move',labels[pos-1]||'—');text('coach-key-line',labels.slice(pos,pos+3).join(' '));
 let black=start.split(' ')[1]==='b'?1:0,base=Number(start.split(' ')[5]||1);
 for(let n=0;n<line.length+black;n+=2){
 let row=free?container:pair.cloneNode(true);
 let num=free?document.createElement('span'):row.firstElementChild;num.textContent=(base+n/2)+'.';if(free)container.append(num);
 for(let k=0;k<2;k++){
 let i=n+k-black,btn=free?document.createElement('button'):row.children[k+1];
 btn.textContent=labels[i]||line[i]||'';btn.disabled=!line[i];btn.dataset.ply=i+1;btn.dataset.moveIdx=i;const active=pos>0&&pos===i+1;btn.classList.toggle('current',active);
 if(active){btn.setAttribute('aria-current','step');if(!free){
 row.className='grid grid-cols-12 items-center py-0.5 px-2 rounded-DEFAULT bg-dark-surface-container-low border-r-2 border-dark-primary';
 num.className='col-span-2 font-mono text-label-sm text-dark-primary';
 btn.className='move-btn col-span-5 text-left font-mono text-label-md text-dark-primary font-semibold current'
 }}
 btn.onclick=()=>{pos=i+1;update()};
 if(free)container.append(btn)
 }
 if(!free)container.append(row);
 for(let [i,v] of branches.entries())if(v.at+black>=n&&v.at+black<n+2){
 let btn=free?document.createElement('button'):branch.cloneNode(true);
 btn.classList.add('variation');btn.style.gridColumn='1/-1';const branchLabel=(v.labels[v.at]||v.line[v.at])+' …';
 if(free)btn.textContent='↳ '+branchLabel;else btn.querySelector('[dir=ltr]').textContent=branchLabel;
 btn.onclick=()=>{branches.splice(i,1);branches.push({line:line.slice(),at:v.at,labels:labels.slice()});line=v.line;labels=v.labels;pos=v.at+1;update()};container.append(btn)
 }}
 if(!line.length&&!free)container.textContent='هنوز حرکتی ثبت نشده است.';
 showPly(container);
 text('opening-line',labels.slice(0,4).join(' ')||'—');
 let atStart=pos===0&&start===initial.start;
 text('board-title',atStart?'بورد آزاد — شروع از ابتدای بازی':'بورد آزاد');
 text('position-title',atStart?'Start Position':pos?'Ply '+pos:'FEN');
 text('position-status',state.result||(atStart?'شروع بازی':pos?'نیم‌حرکت '+pos:'موقعیت دلخواه'));
 }
 function clearPV(){
 pvs.forEach((b,i)=>{b.disabled=true;let score=$('pv-score-'+(i+1))||b.firstElementChild;score.textContent='—';score.nextElementSibling.textContent='—'});
 text('eval-score-label','—');text('engine-best-move-badge','—');$('eval-white').style.height=$('eval-black').style.height='50%';
 }
 let evaluationID=0;function evaluate(){
 const evaluation=++evaluationID;
 clearTimeout(thinking);clearPV();if(!engine||toggle&&!toggle.checked)return;
 let n=version;depthLabel.textContent='در حال تحلیل…';
 thinking=setTimeout(async()=>{
 try{let result=await send('/api/position',{start,line:line.slice(0,pos).join(' '),evaluate:'1',depth:slider.value});
 if(n!==version||evaluation!==evaluationID)return;
 const best=result.lines[0];if(!best){depthLabel.textContent='پایان بازی';return}
 depthLabel.textContent='عمق '+best.depth+' • '+result.lines.length+' شاخه';
 let value=Math.round(50+48*Math.tanh(best.cp/400));$('eval-white').style.height=value+'%';$('eval-black').style.height=(100-value)+'%';
 let format=x=>x.score.includes('#')?x.score:(x.cp/100).toFixed(2);
 text('eval-score-label',format(best));text('engine-best-move-badge',best.pv.split(' ').slice(0,2).join(' '));
 result.lines.forEach((v,i)=>{let b=pvs[i],score=$('pv-score-'+(i+1))||b.firstElementChild;
 score.textContent=format(v);score.nextElementSibling.textContent=v.pv||'—';b.disabled=!v.moves.length;b.onclick=()=>changeLine(v.moves)});
 history[line.slice(0,pos).join(' ')]=best.cp;
 const totals=[[],[]],counts=Array(12).fill(0);
 for(let i=0;i<line.length;i++){
 let before=history[line.slice(0,i).join(' ')],after=history[line.slice(0,i+1).join(' ')];
 if(before===undefined||after===undefined)continue;
 let side=(i+Number(start.split(' ')[1]==='b'))%2;
 const loss=Math.max(0,(before-after)*(side?-1:1));
 let category=loss<=10?2:loss<50?1:loss<100?3:loss<200?4:5;
 counts[category*2+side]++;totals[side].push(100*Math.exp(-loss/180));
 }
 all('[data-summary]').forEach((cell,i)=>{cell.textContent=i<2||!totals[i%2].length?'—':counts[i];cell.title='برآورد بر پایهٔ موقعیت‌های بررسی‌شده؛ تشخیص حرکت درخشان فعال نیست.'});
 all('[data-accuracy]').forEach((cell,i)=>{let a=totals[i];if(!a.length)return;let score=a.reduce((x,y)=>x+y,0)/a.length;cell.textContent='≈'+score.toFixed(1)+'%';cell.title='تخمین محلی بر پایهٔ افت امتیاز در حرکات بررسی‌شده';all('[data-accuracy-bar]')[i].style.width=(score/2)+'%'});
 
 if($('trend')){
 let scores=line.map((_,i)=>history[line.slice(0,i+1).join(' ')]),bars=[];
 scores.forEach((x,i)=>{if(x!==undefined)bars.push('<circle cx="'+((i+.5)*1000/scores.length)+'" cy="'+(50-45*Math.tanh(x/400))+'" r="7" fill="#92bc66"/>')});
 $('trend').innerHTML='<svg viewBox="0 0 1000 100" width="100%" height="100%">'+bars.join('')+'</svg>'
 }
 }catch(e){if(n===version&&evaluation===evaluationID)depthLabel.textContent=e.message}
 },500)
 }
 async function update(){
 let n=++version;pending=true;selected=from='';marks=[];arrows=[];save.elements.start.value=start;save.elements.line.value=line.slice(0,pos).join(' ');
 try{
 let data=await send('/api/position',{start,line:save.elements.line.value,full:line.join(' ')});
 if(n!==version)return;
 state=data;labels=data.moves;lastGood=remember();render();tree();evaluate();if(pos>=line.length)stop();entry.close()
 }catch(e){
 if(n!==version)return;stop();if(lastGood)({start,line,pos,branches,labels}=lastGood);
 save.elements.start.value=start;save.elements.line.value=line.slice(0,pos).join(' ');
 if(entry.open)text('entry-error',e.message);else note(e.message)
 }finally{if(n===version)pending=false}
 }
 const pane=$('tree')||$('moves-grid');
 new ResizeObserver(()=>showPly(pane)).observe(pane);
 document.fonts.ready.then(()=>showPly(pane));
 document.addEventListener('keydown',e=>{
 if(entry.open||e.altKey||e.ctrlKey||e.metaKey||e.target.matches('input,textarea,select,[contenteditable]'))return;
 const target={ArrowLeft:'btn-prev',ArrowRight:'btn-next'}[e.key];
 if(target){e.preventDefault();stop();$(target).click()}
 });
 on('btn-first',()=>{pos=0;update()});on('btn-last',()=>{pos=line.length;update()});
 on('btn-next',()=>{pos=Math.min(line.length,pos+1);update()});on('btn-prev',()=>{pos=Math.max(0,pos-1);update()});
 on('btn-flip',()=>{flipped=!flipped;if(state)render()});
 on('btn-toggle-arrow',()=>{drawing=!drawing;selected=from='';$('btn-toggle-arrow').setAttribute('aria-pressed',String(drawing));render()});
 on('btn-play',()=>{if(timer)return stop();if(!line.length)return note('هنوز حرکتی برای پخش نیست.');
 if(pos===line.length){pos=0;update()}$('btn-play').firstElementChild.textContent='pause';
 timer=setInterval(()=>{if(!pending&&pos<line.length){pos++;update()}},900)});
 document.addEventListener('click',e=>{if(!e.target.closest('#btn-play'))stop()},true);
 on('btn-reset-top',()=>{history={};start=initial.start;line=[];pos=0;branches=[];update()});
 const persist=()=>{if(!pending&&state)save.requestSubmit()};
 on('save-board',persist);on('line-save',persist);
 on('btn-copy-fen',()=>{text('entry-error','');entry.showModal()});on('close-entry',()=>entry.close());
 on('copy-fen',async()=>{try{await navigator.clipboard.writeText(state.fen);text('entry-error','FEN کپی شد')}catch{$('input-game').value=state.fen;$('input-game').select();text('entry-error','Ctrl+C')}});
 $('input-form').onsubmit=e=>{let v=$('input-game').value.trim();if(v.split(' ')[0].split('/').length===8){e.preventDefault();start=v;line=[];pos=0;branches=[];history={};update()}};
 slider.value=initial.depth;badge.textContent='D'+slider.value;
 const depth=x=>{slider.value=x;badge.textContent='D'+slider.value;evaluate()};
 for(let prefix of ['btn-depth-','fb-depth-']){on(prefix+'minus',()=>depth(+slider.value-1));on(prefix+'plus',()=>depth(+slider.value+1))}
 slider.oninput=()=>depth(slider.value);on('btn-fast-analysis',()=>depth(12));on('btn-deep-analysis',()=>depth(24));
 if(toggle){toggle.checked=engine;toggle.onchange=()=>{depthLabel.textContent=toggle.checked?'آماده':'غیرفعال';evaluate()}}
 all('[data-engine-control]').forEach(b=>b.disabled=!engine);
 update().then(()=>{if(params.has('entry'))entry.showModal()})
})();
