const $=id=>document.getElementById(id), ui={token:localStorage.getItem('twiggy_token'),profile:null,cart:null,busy:false,mode:'guest',order:null,tracker:null};
const money=n=>'₹'+Number(n).toLocaleString('en-IN');
async function api(path,method='GET',body){const r=await fetch(path,{method,headers:{'Content-Type':'application/json',...(ui.token?{Authorization:'Bearer '+ui.token}:{})},...(body?{body:JSON.stringify(body)}:{})});const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:data.error||'Request failed');return data}
function el(tag,cls,text){const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined)x.textContent=text;return x}
function scroll(){const x=$('conversation');x.scrollTop=x.scrollHeight}
function msg(role,text){$('welcome')?.remove();const b=el('div','bubble '+role,text);$('conversation').append(b);scroll();return b}
function prompt(text){$('message').value=text;send(text)}
function mode(m){ui.mode=m;for(const [id,key] of [['modeGuest','guest'],['modeSignup','signup'],['modeLogin','login']])$(id).classList.toggle('selected',m===key);$('credentials').hidden=!['signup','login'].includes(m);$('prefs').hidden=m==='login';$('email').required=m==='signup'||m==='login';$('password').required=$('email').required;$('save').textContent=m==='login'?'Log in →':m==='edit'?'Save preferences →':'Get started →'}
for(const [id,m] of [['modeGuest','guest'],['modeSignup','signup'],['modeLogin','login']])$(id).onclick=()=>mode(m);
function allergenKey(x){const k=x.toLowerCase().trim().replace(/[ -]/g,'_');return ({peanuts:'peanut',groundnut:'peanut',groundnuts:'peanut',wheat:'gluten',gluten_free:'gluten',peanut_free:'peanut',peanuts_free:'peanut'})[k]||k}
function openPrefs(){if(ui.busy)return;if(ui.profile){const p=ui.profile;$('city').value=p.city;$('diet').value=p.diet;$('address').value=p.address;$('budget').value=p.budget;$('allergens').value=p.allergens.filter(a=>!['gluten','peanut'].includes(allergenKey(a))).join(', ');$('glutenFree').checked=p.allergens.some(a=>allergenKey(a)==='gluten');$('peanutFree').checked=p.allergens.some(a=>allergenKey(a)==='peanut');$('lat').value=p.lat??'';$('lng').value=p.lng??'';$('dialogTitle').textContent='Your food preferences';$('dialogHint').textContent='Update your profile or sign in with another account.';mode('edit')}else mode('guest');$('formError').textContent='';$('profileDialog').showModal()}
$('city').onchange=()=>{$('lat').value='';$('lng').value='';$('locationStatus').textContent='City changed; add new coordinates if needed.'};
$('useLocation').onclick=()=>{if(!navigator.geolocation){$('locationStatus').textContent='Location not available. Enter coordinates manually.';return}$('locationStatus').textContent='Waiting for permission…';navigator.geolocation.getCurrentPosition(pos=>{$('lat').value=pos.coords.latitude;$('lng').value=pos.coords.longitude;$('locationStatus').textContent='Coordinates ready. Save preferences to use them.'},()=>{$('locationStatus').textContent='Could not access location. You can enter coordinates manually.'},{timeout:10000})};
$('close').onclick=()=>$('profileDialog').close();for(const id of ['account','profileNav','editLocation'])$(id).onclick=openPrefs;
$('profileForm').onsubmit=async e=>{e.preventDefault();const p={city:$('city').value,diet:$('diet').value,address:$('address').value||'City centre (demo)',budget:+$('budget').value,allergens:[...new Set([...$('allergens').value.split(',').map(x=>allergenKey(x)).filter(Boolean),...($('glutenFree').checked?['gluten']:[]),...($('peanutFree').checked?['peanut']:[])])],lat:$('lat').value===''?null:+$('lat').value,lng:$('lng').value===''?null:+$('lng').value};if(ui.mode!=='login'&&(p.lat===null)!==(p.lng===null)){$('formError').textContent='Enter both latitude and longitude, or leave both blank.';return}const creds={email:$('email').value,password:$('password').value};$('save').disabled=true;try{if(ui.mode==='edit'){await api('/api/profile','PUT',p)}else{const r=ui.mode==='login'?await api('/api/login','POST',creds):ui.mode==='signup'?await api('/api/signup','POST',{...creds,profile:p}):await api('/api/eval/token','POST',p);ui.token=r.token;localStorage.setItem('twiggy_token',ui.token)}clearGroup();await refresh();$('profileDialog').close();if(inviteCode())openGroup();}catch(e){$('formError').textContent=e.message}finally{$('save').disabled=false}};
async function refresh(){ui.profile=await api('/api/profile');const p=ui.profile;$('cityLabel').textContent=p.city;$('profileStrip').textContent=({veg:'🌿 Vegetarian',jain:'🌿 Jain',eggetarian:'🥚 Eggetarian',nonveg:'Non-vegetarian'}[p.diet])+' · '+money(p.budget)+' budget'+(p.allergens.length?' · No '+p.allergens.join(', '):'');$('accountLabel').replaceChildren(document.createTextNode('My profile'),el('small','',p.city));drawCart(await api('/api/cart'))}
function drawCart(cart){ui.cart=cart;const count=cart.items.reduce((a,x)=>a+x.quantity,0);$('count').textContent=count;$('subtotal').textContent=$('total').textContent=money(cart.total);$('review').disabled=!count||ui.busy;const container=$('cartItems');container.replaceChildren();if(!count){const empty=el('div','empty');empty.append(el('div','','▱'),el('h3','','Nothing in your cart yet'),el('p','','Ask Genie for a meal and it’ll appear here.'));container.append(empty);return}for(const line of cart.items){const b=el('div','line-item'),d=line.dish;const controls=el('div','controls'),qty=el('div','qty');const minus=el('button','','−'),plus=el('button','','+');minus.setAttribute('aria-label','Decrease '+d.name);plus.setAttribute('aria-label','Increase '+d.name);minus.disabled=plus.disabled=ui.busy;minus.onclick=()=>edit(d.id,line.quantity-1);plus.onclick=()=>edit(d.id,line.quantity+1);qty.append(minus,el('span','',line.quantity),plus);controls.append(qty,el('strong','',money(line.subtotal)));b.append(el('h3','',d.name),el('div','details',d.veg_type+' · '+d.eta_minutes+' min · '+money(d.price)+' each'),controls);container.append(b)}}
async function edit(id,q){if(ui.busy)return;try{drawCart(await api('/api/cart','POST',{dish_id:id,quantity:q,action:'set'}));$('quick').replaceChildren();msg('assistant','Cart updated. Ask me to review it before ordering.')}catch(e){msg('assistant',e.message)}}
function quick(options){$('quick').replaceChildren();for(const [label,text] of options){const b=el('button','',label);b.onclick=()=>prompt(text);$('quick').append(b)}}
async function sse(response,handler){if(!response.ok)throw Error('Request failed ('+response.status+')');const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});let i;while((i=buffer.indexOf('\n\n'))>=0){const frame=buffer.slice(0,i);buffer=buffer.slice(i+2);for(const line of frame.split('\n'))if(line.startsWith('data: '))handler(JSON.parse(line.slice(6)))}}}
async function send(text){if(!text.trim()||ui.busy)return;if(!ui.token){openPrefs();return}ui.busy=true;$('message').value='';$('send').disabled=true;$('quick').replaceChildren();if(ui.cart)drawCart(ui.cart);msg('user',text);const trace=el('details','trace');trace.open=true;trace.append(el('summary','','Genie is working…'));$('conversation').append(trace);let bubble=null,rows=[];try{const response=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+ui.token},body:JSON.stringify({text})});await sse(response,e=>{if(e.type==='tool'){if(e.status==='running'){const row=el('div','trace-line');row.append(el('b','',e.name.replaceAll('_',' ')),el('span','','Running…'));trace.append(row);rows.push(row)}else{const row=rows.at(-1);if(row)row.lastChild.textContent=e.status==='error'?'✕ '+e.summary:'✓ '+e.summary}scroll()}if(e.type==='cart')drawCart(e.cart);if(e.type==='delta'){if(!bubble)bubble=msg('assistant','');bubble.textContent+=e.text;scroll()}if(e.type==='result'){if(!bubble)bubble=msg('assistant',e.text);bubble.textContent=e.text;trace.firstChild.textContent=rows.length+' tool calls';trace.open=false;if(e.picks?.length)quick(e.picks.map(m=>[m.dish.name+' · '+money(m.dish.price),'Order dish '+m.dish.id]));if(e.kind==='preview'||e.kind==='extra_confirmation')quick([['Yes, place order','yes'],['Not now','no']]);if($('voiceReply').checked)readReply(e.text);if(e.order){showOrder(e.order);if(!['DELIVERED','CANCELLED'].includes(e.order.status))watch(e.order.order_id)}scroll()}})}catch(e){msg('assistant',e.message)}finally{ui.busy=false;$('send').disabled=false;if(ui.cart)drawCart(ui.cart);$('message').focus()}}
let orderCard=null;function showOrder(order){ui.order=order;if(!orderCard||!orderCard.isConnected){orderCard=el('div','status-card');$('conversation').append(orderCard)}orderCard.replaceChildren(el('strong','',order.order_id+' · '+order.status.replaceAll('_',' ')),el('div','',order.history.map(x=>x.replaceAll('_',' ')).join(' → ')),el('div','',money(order.cart.total)+' · '+order.address));scroll()}
async function watch(id){ui.tracker?.abort();const ctrl=new AbortController();ui.tracker=ctrl;try{const r=await fetch('/api/orders/'+encodeURIComponent(id)+'/events',{headers:{Authorization:'Bearer '+ui.token},signal:ctrl.signal});await sse(r,showOrder)}catch(e){if(e.name!=='AbortError')console.warn('Tracking disconnected')}}
$('chatForm').onsubmit=e=>{e.preventDefault();send($('message').value)};
document.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>prompt(b.dataset.prompt));
$('trackNav').onclick=()=>prompt('Track my order');$('review').onclick=()=>prompt('review my cart');
$('newChat').onclick=async()=>{if(ui.busy)return;if(ui.token){try{await api('/api/chat/reset','POST')}catch(e){msg('assistant',e.message);return}}$('conversation').replaceChildren();msg('assistant','Ready for a new conversation. What are you craving?');$('quick').replaceChildren();};$('chatNav').onclick=()=>$('message').focus();
(async()=>{if(ui.token){try{await refresh()}catch{localStorage.removeItem('twiggy_token');ui.token=null}}if(!ui.token)openPrefs();else if(inviteCode())openGroup()})();

let exploreSort='rating', exploreRequest=0;
async function openExplore(){if(ui.busy)return;if(!ui.profile){openPrefs();return}if(!$('exploreDialog').open)$('exploreDialog').showModal();await loadExplore()}
async function loadExplore(){
 const p=ui.profile, request=++exploreRequest, out=$('exploreResults');
 if(!p)return;
 const basis=p.lat!=null&&p.lng!=null?'your saved coordinates':'the '+p.city+' city centre';
 $('exploreContext').textContent=p.city+' · '+({veg:'Vegetarian',jain:'Jain',eggetarian:'Eggetarian',nonveg:'Non-vegetarian'}[p.diet])+(p.allergens.length?' · Avoid '+p.allergens.join(', '):'');
 $('exploreBudget').textContent='Up to '+money(p.budget)+' per dish';
 $('exploreNote').textContent=exploreSort==='bestsellers'?'Ranked by non-cancelled simulated orders. Where there are no sales, highest-rated matching dishes are shown instead.':exploreSort==='distance'?'Straight-line distance from '+basis+'. ETA includes preparation and estimated travel.':'Restaurant and dish ratings come from the supplied catalogue.';
 document.querySelectorAll('[data-sort]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.sort===exploreSort)));
 out.replaceChildren(el('p','note','Finding matching restaurants…'));
 try {
  const result=await api('/api/restaurants?sort_by='+encodeURIComponent(exploreSort)+'&max_price='+p.budget+'&limit=8');
  if(request!==exploreRequest)return;
  out.replaceChildren();
  if(!result.restaurants.length){out.append(el('p','note','No open restaurants match your saved diet, exclusions and budget. Try updating your preferences.'));return}
  for(const r of result.restaurants){
   const card=el('article','restaurant-card'), heading=el('div','restaurant-heading'), left=el('div'), meta=el('div','restaurant-meta',r.cuisine+' · '+r.distance_km.toFixed(2)+' km · '+r.eta_minutes+' min from '+basis);
   left.append(el('h3','',r.name),meta);heading.append(left,el('span','rating','★ '+r.rating.toFixed(1)));card.append(heading);
   const dishes=[...r.dishes].sort((a,b)=>exploreSort==='bestsellers'?(b.simulated_sales-a.simulated_sales||b.rating-a.rating||a.price-b.price):(b.rating-a.rating||a.price-b.price)).slice(0,3);
   card.append(el('h4','',exploreSort==='bestsellers'&&dishes.some(d=>d.simulated_sales>0)?'Bestsellers & top-rated picks':'Top-rated matching dishes'));
   for(const d of dishes){
    const line=el('div','discover-dish'), text=el('div'), labels=[];
    if(!d.allergens.includes('gluten'))labels.push('No gluten listed');
    if(!d.allergens.includes('peanut'))labels.push('No peanut listed');
    text.append(el('strong','',d.name),el('small','',money(d.price)+' · ★ '+d.rating.toFixed(1)+' · '+d.eta_minutes+' min'+(exploreSort==='bestsellers'&&d.simulated_sales?' · '+d.simulated_sales+' simulated servings':'')),el('small','allergen-label',labels.join(' · ')));
    const b=el('button','pick-dish','Ask Genie');b.onclick=()=>{if(ui.busy)return;$('exploreDialog').close();prompt('Order dish '+d.id+' ('+d.name+' from '+r.name+')')};line.append(text,b);card.append(line);
   }
   out.append(card);
  }
 }catch(e){if(request===exploreRequest)out.replaceChildren(el('p','note','Could not load restaurants: '+e.message))}
}
for(const id of ['exploreNav','exploreTop','exploreWelcome'])$(id).onclick=openExplore;
$('closeExplore').onclick=()=>$('exploreDialog').close();
$('explorePrefs').onclick=()=>{$('exploreDialog').close();openPrefs()};
document.querySelectorAll('[data-sort]').forEach(b=>b.onclick=()=>{exploreSort=b.dataset.sort;loadExplore()});

// Browser-native speech: opt in, review transcript before sending; no automatic confirmation.
const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
if(!Recognition){$('mic').disabled=true;$('mic').title='Speech recognition is not supported in this browser';$('voiceStatus').textContent='Microphone not supported here; type a message.'}
if(!window.speechSynthesis){$('voiceReply').disabled=true}
let recognition=null;
$('mic').onclick=()=>{
 if(ui.busy||!Recognition)return;
 if(recognition){recognition.stop();return}
 const r=new Recognition();recognition=r;r.lang=$('voiceLang').value;r.interimResults=false;r.maxAlternatives=1;
 r.onstart=()=>{$('voiceStatus').textContent='Listening…';$('mic').setAttribute('aria-pressed','true')};
 r.onresult=e=>{$('message').value=e.results[0][0].transcript;$('voiceStatus').textContent='Review the transcript, then send it.'};
 r.onerror=e=>{$('voiceStatus').textContent='Microphone: '+e.error+'. You can still type.'};
 r.onend=()=>{recognition=null;$('mic').setAttribute('aria-pressed','false');if($('voiceStatus').textContent==='Listening…')$('voiceStatus').textContent='Microphone stopped.'};
 try{window.speechSynthesis?.cancel();r.start()}catch(e){recognition=null;$('voiceStatus').textContent=e.message}
};
function readReply(text){if(!window.speechSynthesis)return;const u=new SpeechSynthesisUtterance(text.slice(0,1200));u.lang=$('voiceLang').value;window.speechSynthesis.cancel();window.speechSynthesis.speak(u)}
$('voiceReply').onchange=()=>{if(!$('voiceReply').checked)window.speechSynthesis?.cancel()};
let groupState=null,groupTimer=null,groupLoading=false,groupEpoch=0;
function inviteCode(){return new URLSearchParams(location.hash.slice(1)).get('group')||''}
function groupLink(code){return location.origin+'/#group='+encodeURIComponent(code)}
function clearGroup(){groupEpoch++;groupState=null;clearInterval(groupTimer);groupTimer=null;$('groupStart').hidden=false;$('groupActive').hidden=true}
async function openGroup(){
 if(ui.busy)return;if(!ui.profile){openPrefs();return}
 if(!$('groupDialog').open)$('groupDialog').showModal();
 $('groupBudget').value=Math.min(10000000,ui.profile.budget*3);
 if(inviteCode()){$('joinCode').value=inviteCode();await groupAction(()=>api('/api/groups/'+encodeURIComponent(inviteCode())+'/join','POST'));return}
 if(groupState)await reloadGroup();
}
async function groupAction(fn){if(groupLoading)return;groupLoading=true;const epoch=groupEpoch;$('groupError').textContent='';try{const g=await fn();if(epoch===groupEpoch&&g){renderGroup(g);if(!groupTimer)groupTimer=setInterval(()=>{if($('groupDialog').open)reloadGroup()},4000)}}catch(e){$('groupError').textContent=e.message}finally{groupLoading=false}}
function reloadGroup(){if(groupState)return groupAction(()=>api('/api/groups/'+encodeURIComponent(groupState.code)))}
async function renderGroup(g){
 const needsChoices=!groupState||groupState.code!==g.code;groupState=g;$('groupStart').hidden=true;$('groupActive').hidden=false;
 $('groupInfo').textContent=g.city+' · '+g.members+' people · '+money(g.total)+' / '+money(g.budget)+' · '+g.state;
 $('groupChoices').hidden=g.state!=='OPEN';$('groupImport').hidden=!g.host||g.state!=='OPEN';$('groupImport').disabled=!g.items.length;
 const out=$('groupItems');out.replaceChildren();
 for(const item of g.items){const row=el('div','discover-dish'), col=el('div');col.append(el('strong','',item.dish.name+' × '+item.quantity),el('small','',item.member+' · '+money(item.subtotal)));row.append(col);if(item.mine&&g.state==='OPEN'){const b=el('button','pick-dish','Remove');b.onclick=()=>groupAction(()=>api('/api/groups/'+encodeURIComponent(g.code)+'/items','POST',{dish_id:item.dish.id,quantity:0}));row.append(b)}out.append(row)}
 if(!g.items.length)out.append(el('p','note','No shared items yet.'));
 if(needsChoices&&g.state==='OPEN'){try{const r=await api('/api/restaurants?limit=30&max_price='+ui.profile.budget);if(groupState?.code!==g.code)return;$('groupDish').replaceChildren();for(const restaurant of r.restaurants){const opt=el('optgroup');opt.label=restaurant.name;for(const d of restaurant.dishes){const o=el('option','',d.name+' · '+money(d.price));o.value=d.id;opt.append(o)}$('groupDish').append(opt)}}catch(e){$('groupError').textContent=e.message}}
}
$('groupNav').onclick=$('groupTop').onclick=openGroup;
$('closeGroup').onclick=()=>$('groupDialog').close();
$('leaveGroup').onclick=()=>{clearGroup();history.replaceState(null,'',location.pathname+location.search)};
$('createGroup').onclick=()=>groupAction(()=>api('/api/groups','POST',{budget:Number($('groupBudget').value)}));
$('joinGroup').onclick=()=>{let code=$('joinCode').value.trim();if(code.includes('#'))code=new URLSearchParams(code.split('#')[1]).get('group')||'';if(!/^[A-Za-z0-9_-]{20,100}$/.test(code)){$('groupError').textContent='Enter a valid invitation link or code.';return}groupAction(()=>api('/api/groups/'+encodeURIComponent(code)+'/join','POST'))};
$('copyGroup').onclick=async()=>{if(!groupState)return;try{await navigator.clipboard.writeText(groupLink(groupState.code));$('groupError').textContent='Invite link copied.'}catch{$('groupError').textContent=groupLink(groupState.code)}};
$('refreshGroup').onclick=reloadGroup;
$('groupAdd').onclick=()=>{if(groupState)groupAction(()=>api('/api/groups/'+encodeURIComponent(groupState.code)+'/items','POST',{dish_id:$('groupDish').value,quantity:Number($('groupQty').value)}))};
$('groupImport').onclick=async()=>{if(!groupState||groupLoading||ui.busy)return;groupLoading=true;try{const cart=await api('/api/groups/'+encodeURIComponent(groupState.code)+'/import','POST');drawCart(cart);clearGroup();history.replaceState(null,'',location.pathname+location.search);$('groupDialog').close();prompt('review my cart')}catch(e){$('groupError').textContent=e.message}finally{groupLoading=false}};
$('groupDialog').addEventListener('close',()=>{clearInterval(groupTimer);groupTimer=null});
