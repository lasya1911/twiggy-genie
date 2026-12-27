const $=id=>document.getElementById(id), ui={token:localStorage.getItem('twiggy_token'),profile:null,cart:null,busy:false,mode:'guest',order:null,tracker:null};
const welcomeTemplate=$('welcome')?.cloneNode(true);
const money=n=>'₹'+Number(n).toLocaleString('en-IN');
const SESSION_EXPIRED='Your session is no longer valid. Log in again or start a fresh demo. No request was retried.';
function recoverSession(token){
 if(!token||token!==ui.token)return false;
 ui.token=null;localStorage.removeItem('twiggy_token');resetAccountDisplay();clearGroup();
 for(const id of ['exploreDialog','groupDialog','reviewDialog'])if($(id).open)$(id).close();
 mode('login');$('dialogTitle').textContent='Reconnect to Genie';$('dialogHint').textContent=SESSION_EXPIRED;
 $('formError').textContent='';if(!$('profileDialog').open)$('profileDialog').showModal();
 msg('assistant',SESSION_EXPIRED);return true;
}
async function api(path,method='GET',body){const token=ui.token;const r=await fetch(path,{method,headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},...(body?{body:JSON.stringify(body)}:{})});const data=await r.json();if(r.status===401&&!['/api/login','/api/signup','/api/eval/token'].includes(path)){recoverSession(token);throw Error(SESSION_EXPIRED)}if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:data.error||'Request failed');return data}
function el(tag,cls,text){const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined)x.textContent=text;return x}
function scroll(){const x=$('conversation');x.scrollTop=x.scrollHeight}
function msg(role,text){$('welcome')?.remove();const b=el('div','bubble '+role,text);$('conversation').append(b);scroll();return b}
function prompt(text){$('message').value=text;send(text)}
function showWelcome(){
 const welcome=welcomeTemplate?.cloneNode(true);
 if(!welcome)return;
 $('conversation').replaceChildren(welcome);
 welcome.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>prompt(b.dataset.prompt));
 welcome.querySelector('#exploreWelcome').onclick=openExplore;
}
function mode(m){ui.mode=m;for(const [id,key] of [['modeGuest','guest'],['modeSignup','signup'],['modeLogin','login']])$(id).classList.toggle('selected',m===key);$('credentials').hidden=!['signup','login'].includes(m);$('prefs').hidden=m==='login';$('email').required=m==='signup'||m==='login';$('password').required=$('email').required;$('save').textContent=m==='login'?'Log in →':m==='edit'?'Save preferences →':'Get started →'}
for(const [id,m] of [['modeGuest','guest'],['modeSignup','signup'],['modeLogin','login']])$(id).onclick=()=>mode(m);
function allergenKey(x){const k=x.toLowerCase().trim().replace(/[ -]/g,'_');return ({peanuts:'peanut',groundnut:'peanut',groundnuts:'peanut',wheat:'gluten',gluten_free:'gluten',peanut_free:'peanut',peanuts_free:'peanut'})[k]||k}
function openPrefs(){if(ui.busy)return;if(ui.profile){const p=ui.profile;$('city').value=p.city;$('diet').value=p.diet;$('address').value=p.address;$('budget').value=p.budget;$('allergens').value=p.allergens.filter(a=>!['gluten','peanut'].includes(allergenKey(a))).join(', ');$('glutenFree').checked=p.allergens.some(a=>allergenKey(a)==='gluten');$('peanutFree').checked=p.allergens.some(a=>allergenKey(a)==='peanut');$('lat').value=p.lat??'';$('lng').value=p.lng??'';$('dialogTitle').textContent='Your food preferences';$('dialogHint').textContent='Update your profile or sign in with another account.';mode('edit')}else mode('guest');$('formError').textContent='';$('profileDialog').showModal()}
$('city').onchange=()=>{$('lat').value='';$('lng').value='';$('locationStatus').textContent='City changed; add new coordinates if needed.'};
$('useLocation').onclick=()=>{if(!navigator.geolocation){$('locationStatus').textContent='Location not available. Enter coordinates manually.';return}$('locationStatus').textContent='Waiting for permission…';navigator.geolocation.getCurrentPosition(pos=>{$('lat').value=pos.coords.latitude;$('lng').value=pos.coords.longitude;$('locationStatus').textContent='Coordinates ready. Save preferences to use them.'},()=>{$('locationStatus').textContent='Could not access location. You can enter coordinates manually.'},{timeout:10000})};
$('close').onclick=()=>$('profileDialog').close();for(const id of ['account','profileNav','editLocation'])$(id).onclick=openPrefs;
$('profileForm').onsubmit=async e=>{e.preventDefault();const p={city:$('city').value,diet:$('diet').value,address:$('address').value||'City centre (demo)',budget:+$('budget').value,allergens:[...new Set([...$('allergens').value.split(/[,;\n/&]|\band\b|\bor\b/i).map(x=>allergenKey(x)).filter(Boolean),...($('glutenFree').checked?['gluten']:[]),...($('peanutFree').checked?['peanut']:[])])],lat:$('lat').value===''?null:+$('lat').value,lng:$('lng').value===''?null:+$('lng').value};if(ui.mode!=='login'&&(p.lat===null)!==(p.lng===null)){$('formError').textContent='Enter both latitude and longitude, or leave both blank.';return}const creds={email:$('email').value,password:$('password').value};$('save').disabled=true;try{if(ui.mode==='edit'){await api('/api/profile','PUT',p)}else{const r=ui.mode==='login'?await api('/api/login','POST',creds):ui.mode==='signup'?await api('/api/signup','POST',{...creds,profile:p}):await api('/api/eval/token','POST',p);resetAccountDisplay();ui.token=r.token;localStorage.setItem('twiggy_token',ui.token)}clearGroup();await refresh();$('profileDialog').close();if(ui.mode!=='edit')showWelcome();if(inviteCode())openGroup();}catch(e){$('formError').textContent=e.message}finally{$('save').disabled=false}};
function resetAccountDisplay(){
 ui.tracker?.abort();ui.tracker=null;ui.order=null;orderCard=null;ui.profile=null;
 exploreRequest++;reviewRequest++;reviewEntries=[];reviewRestaurant=null;
 $('conversation').replaceChildren();$('quick').replaceChildren();$('message').value='';
 $('chatTopic').value='';$('topicHint').textContent='';$('topicAction').hidden=true;
 $('cityLabel').textContent='';$('profileStrip').textContent='';$('accountLabel').textContent='My profile';
 drawCart({items:[],total:0});msg('assistant','Hey! Chef Genie here. What sounds good today?');
 if(window.speechSynthesis)window.speechSynthesis.cancel();
}
async function refresh(){ui.profile=await api('/api/profile');const p=ui.profile;$('cityLabel').textContent=p.city;$('profileStrip').textContent=({veg:'🌿 Vegetarian',jain:'🌿 Jain',eggetarian:'🥚 Eggetarian',nonveg:'Non-vegetarian'}[p.diet])+' · '+money(p.budget)+' budget'+(p.allergens.length?' · No '+p.allergens.join(', '):'');$('accountLabel').replaceChildren(document.createTextNode('My profile'),el('small','',p.city));drawCart(await api('/api/cart'))}
function drawCart(cart){ui.cart=cart;const count=cart.items.reduce((a,x)=>a+x.quantity,0);$('count').textContent=count;$('subtotal').textContent=$('total').textContent=money(cart.total);$('review').disabled=!count||ui.busy;const container=$('cartItems');container.replaceChildren();if(!count){const empty=el('div','empty');empty.append(el('div','cart-empty-icon','🐾'),el('h3','','Nothing in your cart yet'),el('p','','Find something you like, and we’ll keep it here.'));container.append(empty);return}for(const line of cart.items){const b=el('div','line-item'),d=line.dish;const controls=el('div','controls'),qty=el('div','qty');const minus=el('button','','−'),plus=el('button','','+');minus.setAttribute('aria-label','Decrease '+d.name);plus.setAttribute('aria-label','Increase '+d.name);minus.disabled=plus.disabled=ui.busy;minus.onclick=()=>edit(d.id,line.quantity-1);plus.onclick=()=>edit(d.id,line.quantity+1);qty.append(minus,el('span','',line.quantity),plus);controls.append(qty,el('strong','',money(line.subtotal)));const change=el('button','location-action','Change restaurant');change.disabled=ui.busy;change.onclick=()=>prompt('Change restaurant for dish '+d.id);b.append(el('h3','',d.name),el('div','details',(d.restaurant_name||d.restaurant_id)+(d.restaurant_rating!=null?' · ★ '+d.restaurant_rating.toFixed(1):'')),el('div','details',d.veg_type+' · '+d.eta_minutes+' min · '+money(d.price)+' each'),controls,change);container.append(b)}}
async function edit(id,q){if(ui.busy)return;const token=ui.token;try{const cart=await api('/api/cart','POST',{dish_id:id,quantity:q,action:'set'});if(token!==ui.token)return;drawCart(cart);$('quick').replaceChildren();msg('assistant','Cart updated. Ask me to review it before ordering.')}catch(e){if(token===ui.token)msg('assistant',e.message)}}
function quick(options){$('quick').replaceChildren();for(const [label,text] of options){const b=el('button','',label);b.onclick=()=>prompt(text);$('quick').append(b)}}
function orderChoiceButtons(options){return options.map(m=>[(m.recommended?'Recommended: ':'')+m.restaurants.join(' + ')+' · '+money(m.total)+' cart · '+m.eta_minutes+' min','Select option '+m.option_id])}
async function sse(response,handler){if(!response.ok){const err=Error('Request failed ('+response.status+')');err.status=response.status;throw err;}const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});let i;while((i=buffer.indexOf('\n\n'))>=0){const frame=buffer.slice(0,i);buffer=buffer.slice(i+2);for(const line of frame.split('\n'))if(line.startsWith('data: '))handler(JSON.parse(line.slice(6)))}}}
async function send(text){if(!text.trim()||ui.busy)return;if(!ui.token){openPrefs();return}const token=ui.token;ui.busy=true;$('message').value='';$('send').disabled=true;$('quick').replaceChildren();if(ui.cart)drawCart(ui.cart);msg('user',text);const trace=el('details','trace');trace.open=true;trace.append(el('summary','','Genie is working…'));$('conversation').append(trace);let bubble=null,rows=[];try{const response=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+ui.token},body:JSON.stringify({text})});await sse(response,e=>{if(token!==ui.token)return;if(e.type==='tool'){if(e.status==='running'){const row=el('div','trace-line');row.append(el('b','',e.name.replaceAll('_',' ')),el('span','','Running…'));trace.append(row);rows.push(row)}else{const row=rows.at(-1);if(row)row.lastChild.textContent=e.status==='error'?'✕ '+e.summary:'✓ '+e.summary}scroll()}if(e.type==='cart')drawCart(e.cart);if(e.type==='delta'){if(!bubble)bubble=msg('assistant','');bubble.textContent+=e.text;scroll()}if(e.type==='result'){if(!bubble)bubble=msg('assistant',e.text);bubble.textContent=e.text;trace.firstChild.textContent=rows.length+' tool calls';trace.open=false;if(e.picks?.length)quick(e.picks.map(m=>[(m.quantity>1?m.quantity+' × ':'')+m.dish.name+' · '+(m.restaurant||m.dish.restaurant_name||m.dish.restaurant_id)+' · '+money(m.dish.price*(m.quantity||1)),'Order '+(m.quantity>1?m.quantity+' ':'')+'dish '+m.dish.id]));if(e.restaurants?.length&&!e.picks?.length)quick(e.restaurants.slice(0,8).map(r=>['Menu: '+r.name,'Show menu of restaurant '+r.id]));if(e.order_options?.length)quick(orderChoiceButtons(e.order_options));if(e.restaurant_options?.length)quick(e.restaurant_options.map(m=>[(m.recommended?'Recommended: ':'')+m.restaurant+' · ★ '+m.restaurant_rating.toFixed(1)+' · '+money(m.total)+' cart · '+m.dish.eta_minutes+' min','Choose restaurant dish '+m.dish.id+' for dish '+m.source_dish_id]));if(e.restaurant_targets?.length)quick(e.restaurant_targets.map(m=>['Change restaurant for '+m.name,'Change restaurant for dish '+m.dish_id]));if(e.kind==='preview'||e.kind==='extra_confirmation')quick([['Yes, place order','yes'],['Change restaurant','Change restaurant'],['Not now','no']]);if($('voiceReply').checked)readReply(e.text);if(e.order){showOrder(e.order);if(!['DELIVERED','CANCELLED'].includes(e.order.status))watch(e.order.order_id)}scroll()}})}catch(e){if(e.status===401){recoverSession(token)}else if(token===ui.token){trace.firstChild.textContent='Request stopped';trace.open=false;msg('assistant',e.message)}}finally{ui.busy=false;$('send').disabled=false;if(ui.cart)drawCart(ui.cart);$('message').focus()}}
let orderCard=null;function showOrder(order){ui.order=order;if(!orderCard||!orderCard.isConnected){orderCard=el('div','status-card');$('conversation').append(orderCard)}orderCard.replaceChildren(el('strong','',order.order_id+' · '+order.status.replaceAll('_',' ')),el('div','',order.history.map(x=>x.replaceAll('_',' ')).join(' → ')),el('div','',money(order.cart.total)+' · '+order.address));if(order.status==='DELIVERED'){const b=el('button','location-action','Rate & review this order');b.onclick=()=>openReview(null,order.order_id);orderCard.append(b)}scroll()}
async function watch(id){const token=ui.token;ui.tracker?.abort();const ctrl=new AbortController();ui.tracker=ctrl;try{const r=await fetch('/api/orders/'+encodeURIComponent(id)+'/events',{headers:{Authorization:'Bearer '+ui.token},signal:ctrl.signal});await sse(r,order=>{if(!ctrl.signal.aborted&&ui.tracker===ctrl)showOrder(order)})}catch(e){if(e.status===401)recoverSession(token);else if(e.name!=='AbortError')console.warn('Tracking disconnected')}}
$('chatForm').onsubmit=e=>{e.preventDefault();send($('message').value)};
document.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>prompt(b.dataset.prompt));
$('trackNav').onclick=()=>prompt('Track my order');$('review').onclick=()=>prompt('review my cart');
$('newChat').onclick=async()=>{if(ui.busy)return;if(ui.token){try{await api('/api/chat/reset','POST')}catch(e){msg('assistant',e.message);return}}showWelcome();$('quick').replaceChildren();$('chatTopic').value='';$('topicHint').textContent='';$('topicAction').hidden=true;$('message').placeholder='Tell Genie what you’re craving…';};$('chatNav').onclick=()=>$('message').focus();
(async()=>{if(ui.token){try{await refresh()}catch(e){if(ui.token)msg('assistant','Could not load your session. Refresh the page to try again.')}}if(!ui.token&&!$('profileDialog').open)openPrefs();else if(ui.profile&&inviteCode())openGroup()})();

let exploreSort='rating', exploreRequest=0;
async function openExplore(){if(ui.busy)return;if(!ui.profile){openPrefs();return}if(!$('exploreDialog').open)$('exploreDialog').showModal();await loadExplore()}
async function loadExplore(){
 const p=ui.profile, request=++exploreRequest, out=$('exploreResults');
 if(!p)return;
 const basis=p.lat!=null&&p.lng!=null?'your saved coordinates':'the '+p.city+' city centre';
 $('exploreContext').textContent=p.city+' · '+({veg:'Vegetarian',jain:'Jain',eggetarian:'Eggetarian',nonveg:'Non-vegetarian'}[p.diet])+(p.allergens.length?' · Avoid '+p.allergens.join(', '):'');
 $('exploreBudget').textContent='Up to '+money(p.budget)+' per dish';
 $('exploreNote').textContent=exploreSort==='bestsellers'?'Ranked by non-cancelled simulated orders. Where there are no sales, highest-rated matching dishes are shown instead.':exploreSort==='distance'?'Straight-line distance from '+basis+'. ETA includes preparation and estimated travel.':exploreSort==='lowest_rating'?'Lowest catalogue ratings among eligible open restaurants; ratings are a proxy for recommendations.':exploreSort==='fastest'?'Ranked by shortest estimated delivery for an eligible dish.':exploreSort==='slowest'?'Ranked by longest of each restaurant’s earliest eligible dish ETAs.':'Restaurant and dish ratings come from the supplied catalogue.';
 $('exploreNote').textContent+=' Nutrition: calories and portion sizes were not supplied.';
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
   const reviewRow=el('div','review-row');reviewRow.append(el('small','',r.review_count?'Customer reviews: ★ '+r.customer_rating.toFixed(1)+' ('+r.review_count+')':'No customer reviews yet'));
   const menuBtn=el('button','location-action','View menu');menuBtn.onclick=()=>{if(ui.busy)return;$('exploreDialog').close();prompt('Show menu of restaurant '+r.id)};reviewRow.append(menuBtn);
   const reviewBtn=el('button','location-action','Read / write reviews');reviewBtn.onclick=()=>{$('exploreDialog').close();openReview(r.id)};reviewRow.append(reviewBtn);card.append(reviewRow);
   const dishes=[...r.dishes].sort((a,b)=>exploreSort==='bestsellers'?(b.simulated_sales-a.simulated_sales||b.rating-a.rating||a.price-b.price):['fastest','slowest'].includes(exploreSort)?(a.eta_minutes-b.eta_minutes||b.rating-a.rating):(b.rating-a.rating||a.price-b.price)).slice(0,3);
   card.append(el('h4','',exploreSort==='bestsellers'&&dishes.some(d=>d.simulated_sales>0)?'Bestsellers & top-rated picks':['fastest','slowest'].includes(exploreSort)?'Earliest matching dishes':'Top-rated matching dishes'));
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

// Verified customer reviews, displayed as inert text (never interpreted as instructions).
let reviewEntries=[],reviewRestaurant=null,reviewRequest=0;
async function openReview(rid=null,orderId=null){
 if(ui.busy)return;if(!ui.token){openPrefs();return}
 const request=++reviewRequest;reviewRestaurant=rid;reviewEntries=[];
 $('reviewTitle').textContent='Rate & review';$('reviewMessage').textContent='Loading…';$('reviewList').replaceChildren();$('reviewForm').hidden=true;
 if(!$('reviewDialog').open)$('reviewDialog').showModal();
 try{
   if(rid){const data=await api('/api/restaurants/'+encodeURIComponent(rid)+'/reviews');if(request!==reviewRequest)return;
     $('reviewList').append(el('h3','','Customer reviews'),el('p','note',data.review_count?'★ '+data.customer_rating.toFixed(1)+' · '+data.review_count+' verified simulated-order reviews':'No customer reviews yet. Catalogue rating: '+data.catalogue_rating.toFixed(1)));
     for(const r of data.reviews){const line=el('div','review-entry');line.append(el('strong','','★ '+r.stars+'/5'),el('p','',r.comment||'Rating only'));$('reviewList').append(line)}
   }
   const entries=await api('/api/reviewable-orders');if(request!==reviewRequest)return;reviewEntries=entries.filter(x=>!rid||x.restaurant_id===rid);
   const sel=$('reviewOrder');sel.replaceChildren();
   reviewEntries.forEach((x,i)=>{const op=el('option','',x.restaurant_name+' · '+x.order_id+(x.stars?' · Reviewed':''));op.value=String(i);sel.append(op)});
   if(reviewEntries.length){const i=reviewEntries.findIndex(x=>x.order_id===orderId);sel.value=String(i>=0?i:0);populateReview();$('reviewForm').hidden=false;$('reviewMessage').textContent='Reviews are visible to other users; avoid sharing private details.'}
   else $('reviewMessage').textContent='Only restaurants from your delivered simulated orders can be reviewed.';
 }catch(e){if(request===reviewRequest)$('reviewMessage').textContent=e.message}
}
function populateReview(){const x=reviewEntries[Number($('reviewOrder').value)];if(!x)return;$('reviewStars').value=String(x.stars||5);$('reviewText').value=x.comment||''}
$('reviewOrder').onchange=populateReview;
$('reviewForm').onsubmit=async e=>{e.preventDefault();const x=reviewEntries[Number($('reviewOrder').value)];if(!x)return;$('submitReview').disabled=true;try{await api('/api/restaurants/'+encodeURIComponent(x.restaurant_id)+'/reviews','POST',{order_id:x.order_id,stars:Number($('reviewStars').value),comment:$('reviewText').value});await openReview(reviewRestaurant||x.restaurant_id,x.order_id);$('reviewMessage').textContent='Review saved.'}catch(e){$('reviewMessage').textContent=e.message}finally{$('submitReview').disabled=false}};
$('reviewNav').onclick=()=>openReview();
$('openReviews').onclick=()=>{$('exploreDialog').close();openReview()};
$('closeReviews').onclick=()=>$('reviewDialog').close();

// Topic chooser is a drafting aid, not an action or an order instruction.
const chatTopics={
 meal:{draft:'Find me something delicious under ₹300',hint:'Add your cuisine, budget or delivery time.'},
 menu:{draft:'Show menu of ',hint:'Enter the restaurant name or ID from Explore.'},
 recommend:{draft:'Show top-rated restaurants',hint:'Ask for ratings, bestsellers or nearby restaurants.'},
 weather:{draft:'Recommend food based on the weather',hint:'Uses approximate weather for your selected city, never your precise address.'},
 fast:{draft:'Show fastest delivery',hint:'Compare estimated delivery times for matching dishes.'},
 diet:{draft:'Recommend something vegetarian, without peanuts',hint:'Edit the example to match your own dietary preferences.'},
 usual:{draft:'Show my usual order',hint:'Looks at past orders and checks your current preferences.'},
 edit:{draft:'Review my cart',hint:'Ask to change a quantity, swap a dish or preview your cart.'},
 track:{draft:'Track my order',hint:'Shows the status of your latest order.'},
 cancel:{draft:'Cancel my order',hint:'Review the draft before sending. Selecting this topic does not cancel anything.'},
 group:{draft:'',hint:'Create or join a shared cart.',action:'Open group orders',open:()=>openGroup()},
 rating:{draft:'',hint:'Rate a restaurant from a delivered order.',action:'Open reviews',open:()=>openReview()},
 other:{draft:'',hint:'Tell me what you need in your own words.'}
};
let suggestedDraft='';
$('chatTopic').onchange=()=>{
 const topic=chatTopics[$('chatTopic').value];
 const input=$('message');
 if(!input.value.trim()||input.value===suggestedDraft){input.value=topic?.draft||'';suggestedDraft=input.value}
 $('topicHint').textContent=topic?.hint||'';
 const action=$('topicAction');action.hidden=!topic?.action;action.textContent=topic?.action||'';action.onclick=topic?.open||null;
 input.placeholder=$('chatTopic').value==='other'?'Tell Genie what you need…':'Tell Genie what you’re craving…';
 input.focus();
};
