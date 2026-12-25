"""Genie: tool-only commerce access; confirmation controlled by a deterministic state machine."""
import asyncio, re, os, json
from collections import defaultdict
from mcp.client.streamable_http import streamablehttp_client
from mcp import ClientSession
import commerce as c
import extras
import httpx
STATES=defaultdict(dict)
LOCKS=defaultdict(asyncio.Lock)
YES=re.compile(r'^(yes|yes please|haan ji|ha ji|han ji|haan kar do|confirm|confirm order|place order|go ahead|haan|हाँ|order it|yes order it)[.! ]*$',re.I)
NAMES=sorted({d['name'].split(' (')[0].lower() for d in c.DISHES.values()},key=len,reverse=True)
CUISINES=sorted({r['cuisine'].lower() for r in c.RESTAURANTS.values()},key=len,reverse=True)
DESSERTS={'chocolate brownie','fruit custard','gulab jamun','rasmalai','peanut chikki'}
# Deliberately limited, deterministic Hinglish vocabulary. Never translate ambiguous
# confirmation or cancellation into an unconditional approval.
HINGLISH=re.compile(r"\b(?:chahiye|mujhe|kuch|teekha|tikha|mirchi|bina|nahi|nahin|rupaye|rupe|andar|kitna|kaise|karo|kar do|karna|mera|meri|wala|waala|do kar|badal|kam|paas|nashta|khana|sasta|moongfali|jeena|haan|doodh|anda|gehun|mat)\b",re.I)
def normalize_hinglish(text):
    t=text.lower().strip()
    if not HINGLISH.search(t):return text
    # Negations and allergen names before broad action phrases.
    for pattern,replacement in [
        (r'\b(?:cancel mat karo|cancel nahi karna|cancel nahin karna|cancel nahi karo|mat cancel karo)\b',"do not cancel"),
        (r'\b(?:mat hatao|remove mat karo)\b',"do not remove"),
        (r'\b(?:moongphali|moongfali|mungfali|mungphali)\b','peanut'),
        (r'\b(?:doodh|dudh)\b','dairy'),(r'\b(?:anda|ande)\b','egg'),(r'\b(?:gehun|gehu|atta)\b','gluten'),
        (r'\b(?:bina|bagair)\s+','without '),
        (r'\b(peanuts?|dairy|gluten|egg|soy|shellfish|wheat|milk)\s+(?:bilkul\s+)?(?:nahi|nahin|mat)(?:\s+chahiye)?\b',r'no \1'),
        (r'\b(?:kam teekha|kam tikha|kam spicy|zyada teekha nahi|zyada tikha nahi)\b','less spicy'),
        (r'\b(?:teekha|tikha|mirchi wala)\b','spicy'),
        (r'\b(\d[\d,]*)\s*(?:rupaye|rupees|rs\.?|₹)?\s*(?:ke\s+)?(?:andar|se kam|tak|mein)\b',r'under \1'),
        (r'\b(\d+)\s*(?:minute|min|minutes)\s*(?:ke\s+)?(?:andar|mein|me|tak)\b',r'\1 minutes'),
        (r'\b(?:shakahari|shakahaari)\b','vegetarian'),
        (r'\b(?:do kar do|do karna|do karo)\b','make it two'),
        (r'\b(?:teen kar do|teen karo)\b','make it three'),
        (r'\b(?:char kar do|chaar karo)\b','make it four'),
        (r'\b(?:mera order track karo|order kahan hai|order kaha hai)\b','track my order'),
        (r'\b(?:mera order cancel karo|order cancel karo)\b','cancel my order'),
        (r'\b(?:cart dikhao|cart dekho)\b','show cart'),
        (r'\b(?:sabse paas|nazdeek wala)\b','closest restaurant'),
        (r'\b(?:nashta|nasta)\b','breakfast'),
        (r'\b(?:khana|khaana)\b','meal'),
        (r'\b(?:mujhe|kuch|chahiye|mera|meri|main|hai|wala|waala)\b',' '),
    ]:t=re.sub(pattern,replacement,t)
    return re.sub(r'\s+',' ',t).strip()
def words(text):
    text=text.lower().strip()
    text=re.sub(r'\bbiryanis\b','biryani',text)
    return text
def parse(text):
    t=words(text); f={}
    price=re.search(r'(?:under|below|less than|within|budget(?: of)?|up to|max(?:imum)?)\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]*)',t)
    if price:f['budget']=int(price[1].replace(',',''))
    mins=re.search(r'(\d+)\s*(?:minutes?|mins?)',t)
    if mins:f['max_eta']=int(mins[1])
    if 'less spicy' in t or 'mild' in t or 'not spicy' in t:f['max_spice']=2
    elif 'spicy' in t:f['min_spice']=4
    if 'jain' in t:f['diet']='jain'
    elif re.search(r'\b(?:non[- ]?vegetarian|non[- ]?veg)\b',t):f['diet']='nonveg'
    elif 'eggetarian' in t:f['diet']='eggetarian'
    elif 'vegetarian' in t or re.search(r'\bveg\b',t):f['diet']='veg'
    f['allergens']=[x for x,pattern in {'peanut':'peanuts?|groundnuts?','dairy':'dairy|milk','gluten':'gluten|wheat','soy':'soy|soya','egg':'eggs?','tree_nut':'tree nuts?|nuts','shellfish':'shellfish|prawns?'}.items() if re.search(r'(?:no |without |allergic to |avoid )(?:any )?(?:'+pattern+r')\b|\b(?:'+pattern+r')[- ]free',t)]
    for group in re.findall(r'\b(?:no|without|avoid|allergic to)\s+([a-z ,]+)',t):
        for word,allergen in [('peanut','peanut'),('groundnut','peanut'),('gluten','gluten'),('wheat','gluten'),('dairy','dairy'),('milk','dairy'),('soy','soy'),('egg','egg'),('shellfish','shellfish'),('prawn','shellfish'),('tree nut','tree_nut')]:
            if re.search(r'\b'+word+r's?\b',group) and allergen not in f['allergens']:f['allergens'].append(allergen)
    q=re.search(r'\b(?:order|get me|make it|add|for)\s+(\d+|two|three|four|five)\b',t)
    if q:f['quantity']={'two':2,'three':3,'four':4,'five':5}.get(q[1],int(q[1]) if q[1].isdigit() else 1)
    name=next((n for n in NAMES if n in t),None)
    if not name:
        exact_biryani=re.search(r'\b(chicken|paneer|mutton|veg|vegetable|egg) biryani\b',t)
        if exact_biryani:name=exact_biryani[0]
    if not name:
        # Broad named dishes or ingredients are search filters, not generic meal descriptions.
        broad=re.search(r'\b(paneer|biryani|dosa|idli|noodles|pizza|burger|chicken|prawn|rice)\b',t)
        if broad and not re.search(r'\b(?:no|without|avoid|swap)\s+(?:the |any )?'+broad[1]+r'\b',t):name=broad[1]
    if name:f['query']=name
    cuisine=next((x for x in CUISINES if x in t),None)
    if cuisine:f['cuisine']=cuisine
    if 'dessert' in t:f['dessert']=True
    match=re.search(r'\bfrom\s+(.+?)(?:,| whatever| under|$)',t)
    if match:f['restaurant']=match[1].strip()
    return f
async def llm_plan(text,parsed,context):
    """Optional OpenAI-compatible model calls a typed planning tool. Never gets order controls."""
    key=os.getenv('LLM_API_KEY')
    if not key:return parsed,0,False
    schema={'type':'object','properties':{'query':{'type':'string'},'cuisine':{'type':'string'},'budget':{'type':'integer','minimum':1},'max_eta':{'type':'integer','minimum':1},'quantity':{'type':'integer','minimum':1,'maximum':99},'min_spice':{'type':'integer','minimum':1,'maximum':5},'max_spice':{'type':'integer','minimum':1,'maximum':5},'diet':{'type':'string','enum':['veg','jain','eggetarian','nonveg']},'allergens':{'type':'array','items':{'type':'string'}},'restaurant':{'type':'string'},'dessert':{'type':'boolean'}},'additionalProperties':False}
    try:
        async with httpx.AsyncClient(timeout=12) as h:
            r=await h.post(os.getenv('LLM_BASE_URL','https://api.openai.com/v1').rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+key},json={'model':os.getenv('LLM_MODEL','gpt-4o-mini'),'messages':[{'role':'system','content':'Extract only explicit food search constraints from the user. Do not infer missing preferences. Call plan_search. Never confirm an order.'},{'role':'user','content':text}],'tools':[{'type':'function','function':{'name':'plan_search','description':'Extract search constraints','parameters':schema}}],'tool_choice':{'type':'function','function':{'name':'plan_search'}}})
            r.raise_for_status(); j=r.json(); raw=json.loads(j['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
            out={k:v for k,v in raw.items() if k in schema['properties'] and v is not None}
            # A meal description is not a catalogue item. The model sometimes
            # emits query='light lunch' or 'dinner without dairy', which would
            # turn a broad constrained search into an impossible name lookup.
            # Preserve explicit user dish queries from the deterministic parser.
            model_query=out.get('query')
            if isinstance(model_query,str) and 'query' not in parsed:
                q=words(model_query)
                generic_meal=bool(re.search(r'\b(?:lunch|dinner|breakfast|meal|snack|food)\b',q))
                catalogue_match=any(name in q or (len(q)>=3 and q in name) for name in NAMES)
                if generic_meal and not catalogue_match:
                    out.pop('query',None)
            out.update({k:v for k,v in parsed.items() if v!=[]})
            out['allergens']=list(set(parsed.get('allergens',[])+raw.get('allergens',[])))
            usage=j.get('usage',{});cost=(usage.get('prompt_tokens',0)*float(os.getenv('LLM_INPUT_USD_PER_M','0'))+usage.get('completion_tokens',0)*float(os.getenv('LLM_OUTPUT_USD_PER_M','0')))/1e6
            return out,cost,True
    except Exception:return parsed,0,False
async def run(uid,token,text,emit):
    async with LOCKS[uid]:
        state=STATES[uid]; original=text; text=normalize_hinglish(text); t=words(text); p=c.profile(uid); hindi=bool(HINGLISH.search(original))
        async with streamablehttp_client(os.getenv('INTERNAL_MCP_URL','http://127.0.0.1:8000/mcp'),headers={'Authorization':'Bearer '+token},httpx_client_factory=lambda **kw:httpx.AsyncClient(**kw,trust_env=False)) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize()
                async def call(name,**args):
                    await emit({'type':'tool','name':name,'args':args,'status':'running'})
                    r=await session.call_tool(name,args)
                    if r.isError:
                        msg=' '.join(x.text for x in r.content if hasattr(x,'text'))
                        await emit({'type':'tool','name':name,'status':'error','summary':msg})
                        raise c.DomainError(msg)
                    result=r.structuredContent
                    if result is None:result=json.loads(r.content[0].text)
                    await emit({'type':'tool','name':name,'status':'done','summary':('Found '+str(len(result['restaurants']))+' restaurants' if 'restaurants' in result else 'Done')})
                    return result
                async def reply(message,kind='message',**kw):
                    if hindi:
                        hints={'preview':'Order karne ke liye haan boliye.','extra_confirmation':'Ek baar aur haan boliye.','ordered':'Aapka order place ho gaya!','clarify':'Thoda aur batayiye.','no_match':'Is budget aur preference mein matching dish nahi mili.','discovery':'Yeh options hain. Abhi cart mein kuch add nahi hua.','refused':'Yeh aapki restriction ke khilaaf hai.'}
                        if kind in hints:message=hints[kind]+'\n'+message
                    cart=await call('view_cart')
                    await emit({'type':'cart','cart':cart})
                    await emit({'type':'result','text':message,'kind':kind,**kw})
                    return {'text':message,'kind':kind,'cart':cart,**kw}
                async def preview():
                    current=await call('view_cart')
                    exclusions=set(state.get('allergens',[]));diet=state.get('diet')
                    if any(exclusions.intersection(x['dish']['allergens']) or
                           (diet=='jain' and not (x['dish']['veg_type']=='veg' and x['dish']['jain_friendly'])) or
                           (diet=='veg' and x['dish']['veg_type']!='veg') or
                           (diet=='eggetarian' and x['dish']['veg_type']=='nonveg') for x in current['items']):
                        return await reply('Your cart contains a dish that conflicts with a restriction mentioned in this conversation. Please remove or replace that item before ordering.','clarify')
                    pr=await call('preview_order');state['pending']=pr;state['extra']=False
                    cart=pr['cart'];lines=', '.join(f"{x['quantity']} × {x['dish']['name']}" for x in cart['items'])
                    return await reply(f"I've prepared {lines}. Total ₹{cart['total']:,}, estimated {cart['eta_minutes']} min. Deliver to {pr['address']}. Shall I place this order?"+(' This is above ₹2,000, so I will ask for a second confirmation.' if pr['requires_extra_confirmation'] else ''),'preview',preview=pr)
                try:
                    if YES.fullmatch(t):
                        pr=state.get('pending')
                        if not pr:return await reply('There is no pending order preview. What would you like to order?','clarify')
                        if pr['requires_extra_confirmation'] and not state.get('extra'):
                            state['extra']=True
                            return await reply(f"Please confirm once more: place the order for ₹{pr['cart']['total']:,}? Reply yes to proceed.",'extra_confirmation',preview=pr)
                        order=await call('place_order',confirmation_id=pr['confirmation_id'],high_value_confirmed=bool(state.get('extra')))
                        state.pop('pending',None);state['order']=order['order_id']
                        return await reply(f"Order {order['order_id']} placed! I'll keep you updated.",'ordered',order=order)
                    state.pop('pending',None);state['extra']=False
                    if hindi and re.search(r'\b(?:nahi|nahin|mat)\b',t):
                        return await reply('Please clarify the restriction or action before I change anything.','clarify')
                    if re.search(r'\b(track|where is|status)\b',t):
                        order=await call('track_order')
                        return await reply(f"Your order is {order['status'].replace('_',' ').lower()}.",'tracking',order=order)
                    if re.search(r'\bcancel\b',t):
                        if re.search(r"\b(?:do not|don't|dont|never|not|no need to)\s+cancel\b",t):
                            return await reply('Understood. I will not cancel your order.')
                        if not re.search(r'^(?:please\s+)?(?:cancel\s+(?:my |the |this |latest )?order|i (?:want|need) to cancel (?:my |the |this )?order)[.! ]*$',t):
                            return await reply('Do you want me to cancel your latest placed order? You can say cancel my order.','clarify')
                        order=await call('track_order');order=await call('cancel_order',order_id=order['order_id'])
                        return await reply('Your order is cancelled.','cancelled',order=order)
                    cart=await call('view_cart')
                    if t in ('cart','view cart','show cart'):return await reply('Here is your cart.')
                    if t in ('review my cart','review cart','preview order','checkout'):return await preview()
                    if t in ('no','no thanks','not now'):return await reply('No order placed. Your cart is still here.')
                    if re.search(r'\b(?:my usual|usual order|order history|past orders|what should i eat now|recommend for now|time of day|recommend for me)\b',t):
                        f=parse(t); exclusions=sorted(set(state.get('allergens',[]))|set(f.get('allergens',[])))
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(state.get('diet','nonveg'),f.get('diet','nonveg'),key=priority.get)
                        state['allergens']=exclusions
                        if diet!='nonveg':state['diet']=diet
                        args={'max_price':f.get('budget',p.budget),'diet':diet,'allergens':exclusions}
                        args.update({k:f[k] for k in ('max_eta','min_spice','max_spice','cuisine') if k in f})
                        if 'budget' in f or 'max_eta' in f:state['suggestion_limits']={k:f[k] for k in ('budget','max_eta') if k in f}
                        usual=re.search(r'\b(?:my usual|usual order|order history|past orders)\b',t)
                        picks=[]
                        if usual:
                            for did in extras.usual(uid)[:5]:
                                result=await call('search_restaurants',query=did,limit=1,**args)
                                for r in result['restaurants']:
                                    picks.extend({'dish':d,'restaurant':r['name']} for d in r['dishes'] if d['id']==did and (not f.get('restaurant') or f['restaurant'].lower() in r['name'].lower()) and (not f.get('query') or f['query'].lower() in d['name'].lower()))
                                if len(picks)>=3:break
                            label='Your frequently ordered, currently compatible picks'
                        else:
                            period,terms=extras.meal_period()
                            result=await call('search_restaurants',limit=30,**args)
                            matches=[{'dish':d,'restaurant':r['name']} for r in result['restaurants'] for d in r['dishes']]
                            matches=[m for m in matches if any(term in m['dish']['name'].lower() for term in terms)]
                            picks=sorted(matches,key=lambda m:(-m['dish']['rating'],m['dish']['price'],m['dish']['eta_minutes']))[:3]
                            label='Recommendations for '+period+' (India time)'
                        if not picks:return await reply('No matching '+('past orders' if usual else 'time-based picks')+' within your current restrictions. Try ordinary recommendations.','no_match')
                        return await reply(label+'. Nothing added to your cart.\n'+'\n'.join(f"{m['dish']['name']} · {m['restaurant']} · ₹{m['dish']['price']}" for m in picks),'discovery',picks=picks)
                    if 'make it' in t or 'swap' in t or 'remove' in t:
                        if not cart['items']:return await reply('Which dish would you like to order first?','clarify')
                        if len(cart['items'])>1 and ('make it' in t or 'swap' in t or 'remove' in t):return await reply('Which cart item should I change? Please review your cart and select the item.','clarify')
                        line=cart['items'][0]
                        if 'remove' in t:
                            if re.search(r"\b(?:do not|don't|dont|never|not)\s+remove\b",t):return await reply('Understood. I will keep the item in your cart.')
                            if not re.search(r'^(?:please\s+)?remove\b',t):return await reply('Should I remove the current cart item?','clarify')
                            await call('add_to_cart',dish_id=line['dish']['id'],action='remove')
                            return await reply('Removed the item from your cart.')
                        if 'make it' in t:
                            f=parse(t)
                            if not 1<=f.get('quantity',0)<=99:return await reply('How many would you like? Choose between 1 and 99.','clarify')
                            state['allergens']=sorted(set(state.get('allergens',[]))|set(f.get('allergens',[])))
                            priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                            if f.get('diet') in priority:
                                state['diet']=max(state.get('diet','nonveg'),f['diet'],key=priority.get)
                            old_budget=f.get('budget',state.get('constraints',{}).get('budget'))
                            if old_budget and cart['total']-line['subtotal']+line['dish']['price']*f['quantity']>old_budget:
                                return await reply(f'That quantity would exceed your ₹{old_budget} budget. What new budget should I use?','clarify')
                            extra_rules={'allergens':state['allergens']}
                            if state.get('diet'):extra_rules['diet']=state['diet']
                            if f.get('max_eta') is not None:extra_rules['max_eta']=f['max_eta']
                            await call('add_to_cart',dish_id=line['dish']['id'],quantity=f['quantity'],action='set',max_total=old_budget or p.budget*(sum(x['quantity'] for x in cart['items'])-line['quantity']+f['quantity']),**extra_rules)
                            if 'budget' in f:state.setdefault('constraints',{})['budget']=f['budget']
                            return await preview()
                    selected=re.search(r'\bdish (d\d{4})\b',t)
                    # Card labels are display metadata, not extra cuisine/dish filters.
                    # E.g. "Biryani Express" may actually serve Desserts.
                    f=parse(t.split(' (',1)[0] if selected else t)
                    if selected:
                        for k,v in state.pop('suggestion_limits',{}).items():f.setdefault(k,v)
                    discovery=not re.search(r'\b(order|add|swap|get me|buy)\b',t) and bool(re.search(r'\b(closest|nearest|top[- ]rated|highest[- ]rated|best sellers?|bestsellers?|popular dishes|recommend)\b',t))
                    f,cost,used=(f,0,False) if selected or discovery else await llm_plan(text,f,state)
                    prior=state.get('constraints',{})
                    old_allergens=state.get('allergens',[])
                    f['allergens']=sorted(set(old_allergens)|{c.norm(x) for x in f.get('allergens',[]) if isinstance(x,str)})
                    state['allergens']=f['allergens']
                    priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                    if f.get('diet') in priority or state.get('diet') in priority:
                        f['diet']=max(state.get('diet','nonveg'),f.get('diet','nonveg'),key=lambda k:priority.get(k,0))
                        state['diet']=f['diet']
                    # An explicit earlier order constraint follows edits and additional dishes.
                    if ('swap' in t or t.startswith('add ')) and 'budget' not in f and 'budget' in prior:f['budget']=prior['budget']
                    if ('swap' in t or t.startswith('add ')) and 'max_eta' not in f and 'max_eta' in prior:f['max_eta']=prior['max_eta']
                    await emit({'type':'usage','cost_usd':cost,'llm':used})
                    if discovery:
                        sort='distance' if re.search(r'\b(closest|nearest)\b',t) else 'bestsellers' if re.search(r'\b(best sellers?|bestsellers?|popular dishes)\b',t) else 'rating'
                        args={k:f[k] for k in ('cuisine','diet','max_eta','min_spice','max_spice','allergens') if k in f}
                        args.update(max_price=f.get('budget',p.budget),sort_by=sort,limit=5)
                        if f.get('restaurant'):args['query']=f['restaurant']
                        elif f.get('query') and not re.search(r'\b(restaurant|restaurants|best seller|bestseller|recommend)\b',f['query'],re.I):args['query']=f['query']
                        results=(await call('search_restaurants',**args))['restaurants']
                        if not results:return await reply('No matching open restaurants within your saved preferences and budget. Would you like to change your search?','no_match')
                        basis='your saved coordinates' if p.lat is not None and p.lng is not None else 'the city centre (set delivery coordinates for a more accurate result)'
                        lines=[]
                        for r in results:
                            d=r['dishes'][0]
                            label=f"{d['simulated_sales']} simulated servings ordered" if sort=='bestsellers' and d['simulated_sales'] else 'top-rated matching pick'
                            lines.append(f"{r['name']} · ★ {r['rating']:.1f} · {r['distance_km']:.2f} km — {d['name']}, ₹{d['price']}, {d['eta_minutes']} min ({label}; dish ★ {d['rating']:.1f})")
                        return await reply('Here are matching recommendations. Distance is from '+basis+'. Bestseller rankings use simulated orders, with ratings as a fallback. No items were added.\n'+'\n'.join(lines),'discovery',restaurants=results)
                    if not selected and not re.search(r'\b(closest|nearest|top[- ]rated|highest[- ]rated|best sellers?|bestsellers?)\b',t) and not any(k in f for k in ('query','cuisine','restaurant','dessert','min_spice','max_spice','diet','budget','max_eta')) and not f.get('allergens') and not any(x in t for x in ('lunch','dinner','breakfast','meal','snack')):
                        return await reply('What are you in the mood for: a cuisine, a dish, or a budget?','clarify')
                    if 'swap' in t:
                        prior=state.get('constraints',{})
                        f={**{k:prior[k] for k in ('budget','diet','max_eta','allergens') if k in prior},**{k:v for k,v in f.items() if v!=[]}}
                        f['allergens']=list(set(prior.get('allergens',[])+f.get('allergens',[])))
                    qty=f.get('quantity',1)
                    if type(qty) is not int or not 1<=qty<=99:return await reply('Choose a quantity between 1 and 99.','clarify')
                    if 'swap' in t:qty=line['quantity']
                    other_qty=sum(x['quantity'] for x in cart['items']) if t.startswith('add ') else (sum(x['quantity'] for x in cart['items'])-qty if 'swap' in t else 0)
                    budget=f.get('budget',p.budget*(qty+other_qty))
                    if type(budget) is not int or not 1<=budget<=10000000:return await reply('What positive order budget should I use?','clarify')
                    other_total=cart['total'] if t.startswith('add ') else (cart['total']-line['subtotal'] if 'swap' in t else 0)
                    remaining=budget-other_total
                    if remaining<=0:return await reply('Your current cart already uses this budget. Should I replace an item or increase the budget?','clarify')
                    # Explicitly refuse well-known allergen conflicts, even if catalogue labels were incomplete.
                    query=f.get('query','')
                    allergens=set(map(c.norm,p.allergens+f.get('allergens',[])))
                    if ('prawn' in query and 'shellfish' in allergens) or ('egg' in query and 'egg' in allergens):
                        return await reply('That dish conflicts with your saved allergy. I will not add it. Would you like a safe alternative?','refused')
                    args={k:f[k] for k in ('cuisine','diet','max_eta','min_spice','max_spice','allergens') if k in f}
                    args['max_price']=remaining//qty
                    if query and 'swap' not in t:args['query']=query
                    if f.get('dessert'):args['cuisine']='desserts'
                    if f.get('restaurant'):args['query']=f['restaurant']
                    if selected:args['query']=selected[1].upper()
                    if not selected and re.search(r'\b(closest|nearest)\b',t):args['sort_by']='distance'
                    elif re.search(r'\b(best sellers?|bestsellers?)\b',t):args['sort_by']='bestsellers'
                    elif re.search(r'\b(top[- ]rated|highest[- ]rated)\b',t):args['sort_by']='rating'
                    res=await call('search_restaurants',**args)
                    found=[(r,d) for r in res['restaurants'] for d in r['dishes']]
                    if 'swap' in t:found=[(r,d) for r,d in found if d['id']!=line['dish']['id'] and 'paneer' not in d['name'].lower()]
                    if f.get('dessert'):found=[(r,d) for r,d in found if d['name'].split(' (')[0].lower() in DESSERTS]
                    if not found:return await reply('I could not find an open restaurant in your city with a matching safe dish within your constraints. Would you like a different dish or budget?','no_match')
                    if args.get('sort_by')=='distance':key=lambda rd:(rd[0]['distance_km'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='bestsellers':key=lambda rd:(-rd[1]['simulated_sales'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='rating':key=lambda rd:(-rd[0]['rating'],-rd[1]['rating'],rd[1]['price'])
                    else:key=lambda rd:(-rd[1]['rating'],rd[1]['price'],rd[1]['eta_minutes'])
                    r,d=sorted(found,key=key)[0]
                    menu=await call('get_menu',restaurant_id=r['id'])
                    if not any(x['id']==d['id'] for x in menu['dishes']):raise c.DomainError('The dish is no longer available.')
                    rules={'max_total':budget,'allergens':f.get('allergens',[])}
                    if f.get('diet'):rules['diet']=f['diet']
                    if f.get('max_eta') is not None:rules['max_eta']=f['max_eta']
                    if 'swap' in t:
                        await call('add_to_cart',dish_id=d['id'],quantity=qty,action='replace',replace_dish_id=line['dish']['id'],**rules)
                    else:
                        # New requests replace the working selection, unless explicitly adding.
                        if not t.startswith('add ') and cart['items']:
                            for x in cart['items']:await call('add_to_cart',dish_id=x['dish']['id'],action='remove')
                        elif cart['total']+d['price']*qty>budget and 'budget' in f:return await reply('Adding that would exceed your stated budget. Should I replace the cart instead?','clarify')
                        await call('add_to_cart',dish_id=d['id'],quantity=qty,**rules)
                    state['constraints']=f
                    return await preview()
                except c.DomainError as e:return await reply(str(e),'error')
