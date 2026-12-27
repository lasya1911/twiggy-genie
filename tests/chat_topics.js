// Test the real topic handler in a small DOM stub; selection must not send or mutate.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(require('node:path').join(__dirname,'../static/app.js'),'utf8');
const marker='// Topic chooser is a drafting aid';
const snippet=src.slice(src.indexOf(marker));
const fields={chatTopic:{value:''},message:{value:'',placeholder:'',focus(){}},topicHint:{textContent:''},topicAction:{hidden:true,textContent:'',onclick:null}};
const ctx=vm.createContext({$:id=>fields[id],send:()=>{throw new Error('Topic chooser must not send')}});
vm.runInContext(snippet,ctx);
const change=topic=>{fields.chatTopic.value=topic;fields.chatTopic.onchange()};
change('fast');assert.equal(fields.message.value,'Show fastest delivery');
change('weather');assert.equal(fields.message.value,'Recommend food based on the weather');assert.match(fields.topicHint.textContent,/selected city/);
change('cancel');assert.equal(fields.message.value,'Cancel my order');
change('other');assert.equal(fields.message.value,'');
fields.message.value='my unfinished message';change('meal');assert.equal(fields.message.value,'my unfinished message');
change('other');assert.equal(fields.message.value,'my unfinished message');
assert.match(fields.topicHint.textContent,/own words/);
change('group');assert.equal(fields.topicAction.hidden,false);assert.equal(fields.topicAction.textContent,'Open group orders');
change('other');assert.equal(fields.topicAction.hidden,true);
console.log('PASS: topic draft, Other, no auto-send, existing text preserved.');
// Account reset isolates the previous user's visible conversation/order state.
const ids=['conversation','quick','message','chatTopic','topicHint','topicAction','cityLabel','profileStrip','accountLabel'];
const nodes=Object.fromEntries(ids.map(id=>[id,{textContent:'old',value:'old',hidden:false,replaceChildren(){this.cleared=true}}]));
let aborted=false,stopped=false,drawn=null;
const state={tracker:{abort(){aborted=true}},order:{order_id:'old'},profile:{city:'old'}};
const resetCtx=vm.createContext({$:id=>nodes[id],ui:state,orderCard:{},exploreRequest:0,reviewRequest:0,reviewEntries:[1],reviewRestaurant:'old',drawCart:c=>drawn=c,msg:()=>{},window:{speechSynthesis:{cancel(){stopped=true}}}});
const reset=src.slice(src.indexOf('function resetAccountDisplay()'),src.indexOf('async function refresh()'));
vm.runInContext(reset+'\nresetAccountDisplay()',resetCtx);
assert.equal(aborted,true);assert.equal(stopped,true);assert.equal(state.profile,null);assert.equal(state.order,null);assert.equal(nodes.conversation.cleared,true);assert.equal(nodes.message.value,'');assert.equal(drawn.items.length,0);
console.log('PASS: account switch clears previous visible data and aborts tracking.');
