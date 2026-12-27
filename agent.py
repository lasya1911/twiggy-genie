"""Genie: tool-only commerce access; confirmation controlled by a deterministic state machine."""
import asyncio, re, os, json, secrets
from collections import defaultdict
from mcp.client.streamable_http import streamablehttp_client
from mcp import ClientSession
import commerce as c
import extras
import weather_service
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
    text=text.lower().strip().replace('’',"'").replace('‘',"'")
    text=re.sub(r'\bbiryanis\b','biryani',text)
    text=re.sub(r'\b(?:idly|idlis|idlies|idlys)\b','idli',text)
    text=re.sub(r'\bdosas\b','dosa',text)
    return text
def discovery_sort(text):
    if re.search(r"\b(?:least recommended|lowest[- ]rated|worst[- ]rated|lowest rating|poorly rated)\b",text):return 'lowest_rating'
    if re.search(r"\b(?:slowest|longest delivery|longest eta)\b",text):return 'slowest'
    if re.search(r"\b(?:fastest|quickest|shortest delivery|shortest eta)\b",text):return 'fastest'
    if re.search(r"\b(?:closest|nearest)\b",text):return 'distance'
    if re.search(r"\b(?:best sellers?|bestsellers?|popular dishes)\b",text):return 'bestsellers'
    if re.search(r"\b(?:top[- ]rated|highest[- ]rated|most recommended|recommend)\b",text):return 'rating'
    return None

def restaurant_listing(text):
    """A request to browse the catalogue, not to order a meal."""
    if not re.search(r'\brestaurants?\b',text):return False
    if re.search(r'\b(?:menu|add|swap|buy|remove|make it|place order|cancel|track|review|reviews)\b',text):return False
    if re.search(r'\border\b',text) and not re.search(r'\b(?:which|what)\s+restaurants?\b.*\border from\b',text):return False
    return bool(re.search(r'\b(?:what|which|show|list|available|open|nearby|near me|find|any|browse|options|are there|in my city|in the city)\b',text) or re.fullmatch(r'restaurants?[?!. ]*',text) or re.search(r'\brestaurants?\s+(?:in|around|near)\b',text))

def restaurant_mentions(text):
    return [r for r in c.RESTAURANTS.values() if re.search(r'(?<!\w)'+re.escape(r['name'].lower())+r'(?!\w)',text) or re.search(r'\b'+r['id'].lower()+r'\b',text)]
def exclusion_list(text):
    """Extract coordinated ingredient exclusions, including unknown categories.
    Stop at a new meal/action/budget clause rather than treating it as an ingredient.
    Unknown ingredient names are preserved so the commerce layer fails closed.
    """
    intro = re.compile(r"\b(?:allergic\s+to|allerg(?:y|ies)\s*(?:to|:)|intolerant\s+to|intolerance\s*(?:to|:)|cannot eat|can't eat|cannot have|can't have|don't eat|must avoid|unable to eat|without|avoid|no(?!\s+(?:more than|less than|higher than|need\b|thanks\b|thank\b|problem\b|preference\b|restrictions?\b|allergies\b|order\b)))\s+", re.I)
    stop = re.compile(r"[.!?;]|\b(?:under|below|within|not more than|no more than|at most|up to|budget|order|add|get me|bring|find|show|please|i am|i'm|i have|i want|i need|i'm|veg hoon|vegetarian hoon|we are|we want|for lunch|for dinner|from|in my|in the|in this|in that|in \d|arrives?|delivery|that is|that are|which is|which are|but|with)\b|\b\d+\s*(?:minutes?|mins?|rupees)\b|₹",re.I)
    keys=set()
    for match in intro.finditer(text):
        part=stop.split(text[match.end():],maxsplit=1)[0]
        for item in re.split(r"\s*(?:,|/|&|\band\b|\bor\b|\bplus\b)\s*",part):
            item=re.sub(r"^(?:(?:any|both|either|the|also|all|no|without|avoid)\s+)+","",item.strip())
            item=re.sub(r"\s+(?:at all|whatsoever|if possible)$","",item.strip()).strip(" ,:-")
            if not item or item in ('more than','less than','thanks','not now'):continue
            # Existing profile normalization handles common spelling and ingredient aliases.
            keys.update(c.allergen_keys([item]))
    suffix=re.compile(r"([a-z][a-z ,&/-]{0,100})\s+(?:allergies|allergy|intolerance)\b",re.I)
    for match in suffix.finditer(text):
        candidate=re.split(r"\b(?:i have|i've got|with|my)\s+",match[1])[-1]
        items=[re.sub(r"^(?:a |an )","",item.strip()) for item in re.split(r"\s*(?:,|&|\band\b|\bor\b)\s*",candidate)]
        items=[item for item in items if item and item not in ('a','an') and not re.search(r"\b(?:order|show|list|get me|add|want|need)\b",item)]
        if len(items)>1:keys.update(c.allergen_keys(items))
    return keys

def stated_cities(text):
    # A named city is a delivery choice unless it is used only as a food style.
    aliases={**{city.lower():city for city in c.CITIES},'bangalore':'Bengaluru','bombay':'Mumbai','madras':'Chennai','new delhi':'Delhi'}
    return {city for name,city in aliases.items() if re.search(r'\b'+re.escape(name)+r'\b(?!\s+(?:style|cuisine))',text)}

def dish_inquiry(text, stated):
    """Informational dish/price questions are read-only, never implicit orders."""
    if re.search(r'\b(?:how much|what(?: is| are|\'s)? (?:the )?(?:price|cost)|price of|cost of|show (?:me )?(?:prices?|costs?)|list (?:the )?prices?)\b',text):return True
    if re.search(r'\b(?:order|add|swap|buy|place|remove|checkout)\b',text):return False
    return bool((stated.get('query') or stated.get('cuisine') or stated.get('dessert')) and not re.search(r'\b(?:restaurants?|menu)\b',text) and re.search(r'^(?:please\s+)?(?:show|list|browse|what|which|is|are|do you have)\b',text))

def multiple_dishes(text):
    """Extract coordinated explicit dish requests; never discard an unknown item."""
    action=re.search(r"\b(?:place (?:an? |my )?order(?: of| for)?|order(?: of| for)?|add|get me|buy|i want|i would like)\s+(.+)",text)
    if action: food=action[1]
    elif re.match(r"^(?:\d+\s+|one\s+|two\s+|three\s+)?(?:masala dosa|dosa|idli|fries|paneer|biryani|noodles|pizza|burger|rice|chicken|egg)\b",text):food=text
    else:return []
    food=re.split(r"\b(?:under|below|less than|within|not more than|no more than|not over|no higher than|at most|up to|budget|without|no|avoid|allergic|allergy|allergies|from|in \d+|for \d+|i am|i'm|i have|i want|vegetarian|vegan|jain|arrives?|delivery)\b|₹",food,maxsplit=1)[0].strip(" ,")
    # "not X" or "or X" in an item list is ambiguous, not permission to select X.
    parts=[x.strip(" .?!,") for x in re.split(r"\s*(?:,|&|\+|\band\b|\bplus\b)\s*",food) if x.strip(" .?!,")]
    if len(parts)<2:return []
    items=[]
    for part in parts:
        q=re.match(r"^(\d+|one|two|three|four|five|six|seven|eight|nine|ten|a|an)\s+(.*)$",part)
        qty=1
        if q:
            qty=int(q[1]) if q[1].isdigit() else {'a':1,'an':1,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10}[q[1]]
            part=q[2]
        part=re.sub(r"\s+(?:please|for)$","",part).strip()
        if not part:continue
        # The literal remaining phrase is intentional: unknown catalogue items
        # must be reported, not interpreted as another dish by the LLM.
        items.append((part,qty))
    return items if len(items)>1 else []

def parse(text):
    t=words(text); f={}
    matches=restaurant_mentions(t)
    food_text=t
    if len(matches)==1:
        r=matches[0]
        f['restaurant']=r['name'];f['restaurant_id']=r['id']
        food_text=re.sub(r'(?<!\w)'+re.escape(r['name'].lower())+r'(?!\w)|\b'+r['id'].lower()+r'\b',' ',t)

    price=re.search(r'(?:under|below|less than|within|budget(?:\s+(?:of|is|is only))?|up to|max(?:imum)?|no more than|not more than|not over|no higher than|at most|only have|can spend(?: up to)?|(?:for|around)\s*(?=₹|rs\.?|inr))\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]*)(?![\d,]|\s*(?:minutes?|mins?)\b)',t)
    if price:f['budget']=int(price[1].replace(',',''))
    mins=re.search(r'(\d+)\s*(?:minutes?|mins?)',t)
    if mins:f['max_eta']=int(mins[1])
    if 'less spicy' in t or 'mild' in t or 'not spicy' in t:f['max_spice']=2
    elif 'spicy' in t:f['min_spice']=4
    if 'jain' in t:f['diet']='jain'
    elif re.search(r'\b(?:non[- ]?vegetarian|non[- ]?veg)\b',t):f['diet']='nonveg'
    elif 'eggetarian' in t:f['diet']='eggetarian'
    elif 'vegetarian' in t or re.search(r'\bveg\b',t):f['diet']='veg'
    exclusion=r"(?:no|without|avoid|allergic to|allergy to|allergies to|intolerant to|cannot eat|can't eat|cannot have|can't have|don't eat|must avoid|unable to eat)"
    patterns={'peanut':r'peanuts?|groundnuts?', 'dairy':r'dairy|milk|lactose', 'gluten':r'gluten|wheat', 'soy':r'soy|soya', 'egg':r'eggs?', 'tree_nut':r'tree nuts?|nuts?|almonds?|cashews?|walnuts?|pistachios?|hazelnuts?', 'shellfish':r'shellfish|prawns?|shrimps?|crab|lobster'}
    f['allergens']=[]
    for allergen,pattern in patterns.items():
        if re.search(r'\b'+exclusion+r'\s+(?:any )?(?:'+pattern+r')\b|\b(?:'+pattern+r')(?:[- ]free|\s+(?:allerg(?:y|ies)|intolerance|are not safe|is not safe|are unsafe|is unsafe))\b',t):
            f['allergens'].append(allergen)
    f['allergens']=sorted(set(f['allergens'])|exclusion_list(t))
    # Unqualified nut exclusions conservatively cover both peanuts and tree nuts.
    if re.search(r'\b'+exclusion+r'\s+(?:any )?nuts?\b|\bnuts?[- ](?:free|allerg(?:y|ies))\b',t):
        if 'peanut' not in f['allergens']:f['allergens'].append('peanut')
    for unknown in ('sesame','mustard','fish','celery','sulphites','sulfites','lupin'):
        if re.search(r'\b'+exclusion+r'\s+(?:any )?'+unknown+r'\b|\b'+unknown+r'\s+allerg(?:y|ies)\b',t):
            f['allergens'].append(unknown)
    q=re.search(r'\b(?:order|get me|make it|add|for)\s+(\d+|two|three|four|five)\b',t)
    if q:f['quantity']={'two':2,'three':3,'four':4,'five':5}.get(q[1],int(q[1]) if q[1].isdigit() else 1)
    name=next((n for n in NAMES if n in food_text),None)
    if not name:
        exact_biryani=re.search(r'\b(chicken|paneer|mutton|veg|vegetable|egg) biryani\b',food_text)
        if exact_biryani:name=exact_biryani[0]
    if not name:
        # Broad named dishes or ingredients are search filters, not generic meal descriptions.
        broad=re.search(r'\b(paneer|biryani|dosa|idli|noodles|pizza|burger|chicken|prawn|rice)\b',food_text)
        if broad and not re.search(r'\b(?:no|without|avoid|swap)\s+(?:the |any )?'+broad[1]+r'\b',t):name=broad[1]
    if name:f['query']=name
    cuisine=next((x for x in CUISINES if x in food_text),None)
    if cuisine:f['cuisine']=cuisine
    if 'dessert' in food_text:f['dessert']=True
    match=re.search(r'\bfrom\s+(.+?)(?:,| whatever| under|$)',t)
    if match and not matches:f['restaurant']=re.split(r'\s+(?:under|below|within|with no|without|no more than)\b',match[1],maxsplit=1)[0].strip()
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
                    limits=state.get('constraints',{})
                    if limits.get('budget') is not None and current['total']>limits['budget']:
                        return await reply(f"Your cart exceeds the stated ₹{limits['budget']} budget. Reduce the quantity or give me a new order budget.",'clarify')
                    if limits.get('max_eta') is not None and current['eta_minutes']>limits['max_eta']:
                        return await reply("Your cart exceeds the delivery time you requested. Choose a faster option or tell me a new time limit.",'clarify')
                    pr=await call('preview_order');state['pending']=pr;state['extra']=False
                    cart=pr['cart'];lines='\n'.join(f"{x['quantity']} × {x['dish']['name']} — {x['dish']['restaurant_name']} (restaurant ★ {x['dish']['restaurant_rating']:.1f})" for x in cart['items'])
                    selection_help="\nYou can choose another restaurant for any item before confirming. Say 'change restaurant' or choose the button beside the item."
                    return await reply(f"Here's what I've got for you:\n{lines}\nTotal: ₹{cart['total']:,} · Estimated delivery: {cart['eta_minutes']} min.\nDelivery address: {pr['address']}.\nHappy with this? Reply yes to place your order."+selection_help+(' This is above ₹2,000, so I will ask for a second confirmation.' if pr['requires_extra_confirmation'] else ''),'preview',preview=pr)
                async def offer_orders(cart,plans,rules,constraints,action,replace_id=None):
                    options=[];stored={}
                    for plan in plans:
                        code=secrets.token_hex(4).upper()
                        lines=[{'dish':d,'quantity':q,'restaurant':r['name'],'restaurant_rating':r['rating']} for r,d,q in plan]
                        cost=sum(x['dish']['price']*x['quantity'] for x in lines)
                        other=cart['total'] if action=='add_many' else (cart['total']-next(x['subtotal'] for x in cart['items'] if x['dish']['id']==replace_id) if action=='replace' else 0)
                        total=cost+other
                        names=list(dict.fromkeys(x['restaurant'] for x in lines))
                        retained=[x['dish']['eta_minutes'] for x in cart['items'] if action=='add_many' or (action=='replace' and x['dish']['id']!=replace_id)]
                        item={'option_id':code,'restaurants':names,'items':lines,'total':total,'eta_minutes':max([x['dish']['eta_minutes'] for x in lines]+retained),'recommended':not options}
                        options.append(item);stored[code]=plan
                    state['order_offer']={'revision':cart['revision'],'options':stored,'rules':rules,'constraints':constraints,'action':action,'replace_id':replace_id,'public_options':options}
                    labels=[]
                    for opt in options:
                        label=('Recommended: ' if opt['recommended'] else '')+', '.join(opt['restaurants'])
                        details='; '.join(f"{x['quantity']} × {x['dish']['name']} from {x['restaurant']} (★ {x['restaurant_rating']:.1f}, ₹{x['dish']['price']*x['quantity']:,}, {x['dish']['eta_minutes']} min)" for x in opt['items'])
                        labels.append(f"{label}: {details}. Cart total ₹{opt['total']:,}. Select option {opt['option_id']}.")
                    return await reply("Which restaurant would you like to order from? I recommend the first eligible option. Choose a restaurant or the offered combination below. Nothing has been added to your cart.\n"+'\n'.join(labels),'choose_restaurant',order_options=options)
                async def apply_offer(offer,code,cart):
                    if not offer or offer['revision']!=cart['revision'] or code not in offer['options']:
                        return await reply('This restaurant selection is no longer current. Please request your dishes again. Nothing was changed.','clarify')
                    plan=offer['options'][code]
                    # Recheck the selected restaurant and exact dish; the transaction
                    # independently enforces saved and request-specific restrictions.
                    for r,d,q in plan:
                        menu=await call('get_menu',restaurant_id=r['id'])
                        if not menu['restaurant']['is_open'] or not any(x['id']==d['id'] for x in menu['dishes']):
                            return await reply('A selected dish or restaurant is no longer available. Nothing was changed.','no_match')
                    primary=[{'dish_id':d['id'],'quantity':q} for r,d,q in plan]
                    if offer['action']=='replace':
                        await call('add_to_cart',**primary[0],action='replace',replace_dish_id=offer['replace_id'],**offer['rules'])
                    else:
                        await call('add_to_cart',**primary[0],action=offer['action'],additional_items=primary[1:],**offer['rules'])
                    state['constraints']=offer['constraints']
                    state.pop('alternative_offer',None)
                    return await preview()
                try:
                    if re.fullmatch(r'(?:hi|hello|hey|hey genie|hello genie|good morning|good afternoon|good evening)[.! ]*',t):
                        return await reply("Hey! I'm Genie. What are you in the mood for? You can give me a dish, a budget or even your delivery time.",'clarify')
                    if re.fullmatch(r'(?:thanks|thank you|thank you genie|thanks genie|great thanks|okay thanks)[.! ]*',t):
                        message="You're welcome! Let me know if you'd like anything else."
                        if state.get('pending'):message+=" Your order is still waiting for confirmation."
                        return await reply(message)
                    if YES.fullmatch(t):
                        pr=state.get('pending')
                        if not pr:return await reply('Please choose a specific restaurant first; no order is waiting for approval.' if state.get('order_offer') else 'Nothing is waiting for approval yet. What would you like to order?','clarify',**({'order_options':state['order_offer']['public_options']} if state.get('order_offer') else {}))
                        if pr['requires_extra_confirmation'] and not state.get('extra'):
                            state['extra']=True
                            return await reply(f"That's a larger order at ₹{pr['cart']['total']:,}. Just to be sure, would you like me to place it? Reply yes again to proceed.",'extra_confirmation',preview=pr)
                        order=await call('place_order',confirmation_id=pr['confirmation_id'],high_value_confirmed=bool(state.get('extra')))
                        state.pop('pending',None);state['order']=order['order_id']
                        return await reply(f"You're all set! Order {order['order_id']} is placed. You can follow its progress right here.",'ordered',order=order)
                    state.pop('pending',None);state['extra']=False
                    order_offer=state.pop('order_offer',None)
                    # Apply explicit restrictions before read-only and edit branches.
                    stated=parse(t)
                    state['allergens']=sorted(set(state.get('allergens',[]))|set(stated['allergens']))
                    if re.search(r"\b(?:allerg(?:y|ies|ic)|intoleran(?:ce|t))\b",t) and not stated['allergens']:
                        return await reply("Which ingredient are you allergic or intolerant to? I won't change the cart until you clarify.",'clarify')
                    if re.search(r"\b(?:do not|don't|dont|never|no need to|not going to)\s+(?:order|add|buy|place|swap|get me|make it)\b|\b(?:just browsing|only wanted to ask|don't want to order|not ready to order)\b",t):
                        return await reply("Understood. I won't make any changes or place an order.")
                    if hindi and re.search(r'\b(?:nahi|nahin|mat)\b',t):
                        return await reply('Please clarify the restriction or action before I change anything.','clarify')
                    cities=stated_cities(t)
                    if any(city!=p.city for city in cities):
                        return await reply(f"Your delivery city is {p.city}, but you mentioned "+', '.join(sorted(cities-{p.city}))+". Please update your delivery city in your profile first. Nothing was added.",'clarify')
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
                    unknown=c.allergen_keys(state.get('allergens',[]))-c.KNOWN_ALLERGENS
                    if unknown:
                        labels=', '.join(x.replace('_',' ') for x in sorted(unknown))
                        return await reply(f"I can't verify {labels} from the supplied ingredient/allergen data. I won't add or order anything that I can't check. Nothing was changed.",'refused')
                    selection=re.fullmatch(r'(?:choose|select) (?:restaurant )?option ([0-9a-f]{8})[.! ]*',t)
                    if selection:
                        return await apply_offer(order_offer,selection[1].upper(),await call('view_cart'))
                    if order_offer:
                        named=re.sub(r'^(?:choose restaurant |select restaurant |order from |from |choose |select )','',t).strip(' .!?')
                        matches=[x for x in order_offer['public_options'] if len(x['restaurants'])==1 and (x['restaurants'][0].lower()==named or any(y['dish']['restaurant_id'].lower()==named for y in x['items']))]
                        if len(matches)==1:return await apply_offer(order_offer,matches[0]['option_id'],await call('view_cart'))
                        if named in ('recommended','recommended option','first option'):
                            return await apply_offer(order_offer,order_offer['public_options'][0]['option_id'],await call('view_cart'))
                        if matches or restaurant_mentions(named) or re.match(r'^(?:choose restaurant|select restaurant|order from|from)\b',t):
                            state['order_offer']=order_offer
                            return await reply('Please select one of the offered restaurant options for these dishes. I have not changed your cart.','clarify',order_options=order_offer['public_options'])
                    # Weather is an explicit, read-only discovery path. It never
                    # calls add_to_cart, preview_order or place_order on this turn.
                    if re.search(r"\b(?:weather|rainy|raining|rainy day|hot day|cold day|monsoon)\b",t):
                        state.pop('alternative_offer',None);state.pop('suggestion_limits',None)
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(stated.get('diet','nonveg'),state.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        exclusions=sorted(c.allergen_keys(state.get('allergens',[])))
                        cap=stated.get('budget',p.budget)
                        qty=stated.get('quantity',1)
                        if not 1<=cap<=10000000 or not 1<=qty<=99 or cap<qty:
                            return await reply('What positive budget and quantity should I use? Nothing was changed.','clarify')
                        weather=await weather_service.current_weather(p.city)
                        period,terms=extras.meal_period()
                        if weather is None:
                            label=f"Current weather for {p.city} is unavailable. Here are {period} ideas (India time) instead."
                        else:
                            style,weather_terms=weather_service.preferred_terms(weather)
                            terms=weather_terms or terms
                            label=f"{p.city} city-centre weather: {weather.temperature:.1f}°C, {weather.label} (Open-Meteo model estimate). Here are {style}."
                            if weather.code in weather_service.RAIN:
                                label+=' Actual delivery times may vary during rain; the listed ETA is the normal simulated estimate.'
                        args={k:stated[k] for k in ('cuisine','max_eta','min_spice','max_spice') if k in stated}
                        if stated.get('dessert'):args['cuisine']='desserts'
                        if stated.get('restaurant'):args['query']=stated['restaurant']
                        elif stated.get('query'):args['query']=stated['query']
                        result=await call('search_restaurants',city=p.city,limit=50,max_price=cap//qty,diet=diet,allergens=exclusions,**args)
                        matches=[{'dish':d,'restaurant':r['name'],'quantity':qty} for r in result['restaurants'] for d in r['dishes'] if (not stated.get('restaurant_id') or r['id']==stated['restaurant_id']) and (not stated.get('restaurant') or stated['restaurant'].lower() in r['name'].lower()) and (not stated.get('query') or stated['query'].lower() in d['name'].lower()) and (not stated.get('dessert') or d['name'].split(' (')[0].lower() in DESSERTS)]
                        preferred=[m for m in matches if any(term in m['dish']['name'].lower() for term in terms)]
                        if not preferred and matches:label+=' No exact weather-themed match; these are other compatible catalogue options.'
                        picks=[];seen=set()
                        for m in sorted(preferred or matches,key=lambda m:(-m['dish']['rating'],m['dish']['price'],m['dish']['eta_minutes'],m['dish']['id'])):
                            name=m['dish']['name'].split(' (')[0].lower()
                            if name in seen:continue
                            seen.add(name);picks.append(m)
                            if len(picks)==3:break
                        if not picks:return await reply(label+' No dishes meet your current restrictions, budget or delivery limit. Nothing was added.','no_match')
                        limits={k:stated[k] for k in ('max_eta','min_spice','max_spice') if k in stated}
                        limits.update(budget=cap,quantity=qty)
                        state['alternative_offer']={'ids':[m['dish']['id'] for m in picks],'limits':limits,'diet':diet,'allergens':exclusions,'budget':cap,'quantity':qty}
                        return await reply(label+" Nothing has been added. Choose a dish for a fresh cart preview.\n"+'\n'.join(f"{m['quantity']} × {m['dish']['name']} · {m['restaurant']} · ₹{m['dish']['price']*qty:,} · {m['dish']['eta_minutes']} min" for m in picks),'discovery',picks=picks)
                    if restaurant_listing(t) and discovery_sort(t) is None:
                        exclusions=sorted(c.allergen_keys(state.get('allergens',[])))
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(stated.get('diet','nonveg'),state.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        cap=stated.get('budget',p.budget)
                        args={k:stated[k] for k in ('cuisine','max_eta','min_spice','max_spice') if k in stated}
                        if stated.get('restaurant_id'):args['query']=stated['restaurant']
                        elif stated.get('query'):args['query']=stated['query']
                        results=(await call('search_restaurants',city=p.city,max_price=cap,diet=diet,allergens=exclusions,limit=50,**args))['restaurants']
                        if stated.get('restaurant_id'):results=[r for r in results if r['id']==stated['restaurant_id']]
                        if not results:return await reply(f"No open restaurants in {p.city} match your dietary preferences and ₹{cap} per-dish budget. Nothing was added.",'no_match')
                        lines=[f"{r['name']} ({r['id']}) · {r['cuisine']} · ★ {r['rating']:.1f} · from {r['eta_minutes']} min" for r in results]
                        return await reply(f"Here are {len(results)} open restaurants in {p.city} with dishes matching your preferences and ₹{cap} per-dish budget:\n"+'\n'.join(lines)+"\nChoose any restaurant to view its menu. Nothing has been added.",'discovery',restaurants=results)
                    if dish_inquiry(t,stated) and not re.search(r'\b(?:my cart|my order|cart total|order total)\b',t):
                        if not any(k in stated for k in ('query','restaurant','cuisine','dessert')):
                            return await reply('Which dish or restaurant would you like prices for? Nothing was added.','clarify')
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(stated.get('diet','nonveg'),state.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        exclusions=sorted(c.allergen_keys(state.get('allergens',[])))
                        cap=stated.get('budget',p.budget)
                        args={k:stated[k] for k in ('cuisine','max_eta','min_spice','max_spice') if k in stated}
                        if stated.get('dessert'):args['cuisine']='desserts'
                        if stated.get('restaurant'):args['query']=stated['restaurant']
                        elif stated.get('query'):args['query']=stated['query']
                        results=(await call('search_restaurants',city=p.city,max_price=cap,diet=diet,allergens=exclusions,limit=50,**args))['restaurants']
                        options=[(r,d) for r in results for d in r['dishes'] if (not stated.get('restaurant_id') or r['id']==stated['restaurant_id']) and (not stated.get('restaurant') or stated['restaurant'].lower() in r['name'].lower()) and (not stated.get('query') or stated['query'] in d['name'].lower())]
                        if not options:return await reply(f"No matching dishes in {p.city} within your preferences and ₹{cap} per-dish budget. Nothing was added.",'no_match')
                        options=sorted(options,key=lambda rd:(rd[1]['price'],-rd[1]['rating'],rd[1]['eta_minutes']))[:6]
                        picks=[{'dish':d,'restaurant':r['name']} for r,d in options]
                        state['alternative_offer']={'ids':[d['id'] for r,d in options],'limits':{**{k:stated[k] for k in ('max_eta','min_spice','max_spice') if k in stated},'diet':diet,'allergens':exclusions,'budget':cap,'quantity':1}}
                        lines=[f"{d['name']} · {r['name']} · ₹{d['price']} · {d['eta_minutes']} min" for r,d in options]
                        return await reply(f"Here are matching dishes in {p.city}, up to ₹{cap} per dish:\n"+'\n'.join(lines)+"\nNothing has been added. Choose a dish if you want a cart preview.",'discovery',picks=picks)
                    cart=await call('view_cart')
                    # A restaurant change is a read-only comparison followed by a
                    # revision-bound explicit selection. No silent substitutions.
                    choice=re.fullmatch(r'choose restaurant dish (d\d{4}) for dish (d\d{4})[.! ]*',t)
                    switch=re.fullmatch(r'(?:please )?(?:change restaurant|show restaurant options|recommend(?: a)? restaurant(?: for my cart)?)(?: for dish (d\d{4}))?(?: to (r\d{3}|.+?))?[.! ]*',t)
                    restaurant_offer=state.pop('restaurant_offer',None)
                    if choice or switch:
                        if not cart['items']:
                            return await reply('Which dish would you like to order first? I can recommend matching restaurants.','clarify')
                        source=choice[2].upper() if choice else (switch[1] or '').upper()
                        if not source and len(cart['items'])==1:source=cart['items'][0]['dish']['id']
                        line=next((x for x in cart['items'] if x['dish']['id']==source),None)
                        if not line:
                            return await reply('Which cart item should come from a different restaurant? Choose an item below. Nothing was changed.','clarify',restaurant_targets=[{'dish_id':x['dish']['id'],'name':x['dish']['name']} for x in cart['items']])
                        if choice and (not restaurant_offer or restaurant_offer['revision']!=cart['revision'] or restaurant_offer['source']!=source or choice[1].upper() not in restaurant_offer['ids']):
                            return await reply('That restaurant choice is no longer current. Choose Change restaurant again. Nothing was changed.','clarify')
                        old=line['dish'];qty=line['quantity'];base=old['name'].split(' (')[0].lower()
                        prior=state.get('constraints',{})
                        exclusions=sorted(c.allergen_keys(state.get('allergens',[])))
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(state.get('diet','nonveg'),stated.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        budget=prior.get('budget')
                        cap=(budget-cart['total']+line['subtotal'])//qty if budget is not None else p.budget
                        args={k:prior[k] for k in ('max_eta','min_spice','max_spice') if k in prior}
                        results=(await call('search_restaurants',city=p.city,query=base,limit=50,max_price=max(0,cap),diet=diet,allergens=exclusions,**args))['restaurants']
                        candidates=[(r,d) for r in results for d in r['dishes'] if d['name'].split(' (')[0].lower()==base and (r['id']!=old['restaurant_id'] or d['id']==source) and (d['id']==source or not any(x['dish']['id']==d['id'] for x in cart['items']))]
                        # Preserve the exact variant when possible; show its actual name.
                        # The default ordering favors restaurant rating, then price and ETA.
                        candidates.sort(key=lambda rd:(-rd[0]['rating'],rd[1]['name']!=old['name'],rd[1]['price'],rd[1]['eta_minutes'],rd[1]['id']))
                        by_restaurant={}
                        for r,d in candidates:by_restaurant.setdefault(r['id'],(r,d))
                        options=list(by_restaurant.values())
                        target=choice[1].upper() if choice else None
                        if switch and switch[2]:
                            named=switch[2].strip().lower()
                            matches=[(r,d) for r,d in options if r['id'].lower()==named or r['name'].lower()==named]
                            if len(matches)!=1:
                                return await reply('That restaurant cannot supply this dish within your current preferences and budget. Nothing was changed. Try Change restaurant to compare available choices.','no_match')
                            target=matches[0][1]['id']
                        if target:
                            match=next(((r,d) for r,d in options if d['id']==target),None)
                            if not match:return await reply('That restaurant is no longer eligible. Nothing was changed.','no_match')
                            r,d=match
                            menu=await call('get_menu',restaurant_id=r['id'])
                            if not menu['restaurant']['is_open'] or not any(x['id']==d['id'] for x in menu['dishes']):
                                return await reply('That restaurant or dish is no longer available. Nothing was changed.','no_match')
                            if target!=source:
                                # Keep persistent cart rules, including total budget and ETA.
                                await call('add_to_cart',dish_id=target,quantity=qty,action='replace',replace_dish_id=source,allergens=exclusions,diet=diet)
                            return await preview()
                        if not options:
                            return await reply('No restaurant options match this dish and your restrictions. Your cart is unchanged.','no_match')
                        options=options[:6]
                        state['restaurant_offer']={'revision':cart['revision'],'source':source,'ids':[d['id'] for r,d in options]}
                        picks=[{'restaurant':r['name'],'restaurant_rating':r['rating'],'dish':d,'quantity':qty,'total':cart['total']-line['subtotal']+d['price']*qty,'recommended':i==0,'source_dish_id':source} for i,(r,d) in enumerate(options)]
                        lines='\n'.join(f"{'Recommended: ' if i==0 else ''}{r['name']} · restaurant ★ {r['rating']:.1f} · {d['name']} · ₹{d['price']*qty:,} for {qty} · {d['eta_minutes']} min (cart ₹{cart['total']-line['subtotal']+d['price']*qty:,})"+(' · current restaurant' if d['id']==source else '') for i,(r,d) in enumerate(options))
                        return await reply(f"Here are restaurant options for {old['name']}, ranked by catalogue restaurant rating, with price and delivery estimates. Choose a restaurant to get a fresh preview. Your cart is unchanged.\n"+lines,'restaurant_choice',restaurant_options=picks)
                    if t in ('cart','view cart','show cart') or (dish_inquiry(t,stated) and re.search(r'\b(?:my cart|cart total)\b',t)):return await reply('Here is your cart.')
                    if re.search(r'\b(?:calories|calorie|kcal|nutrition|nutritional)\b',t):
                        return await reply('The supplied catalogue has no calories, portion weights or nutrition values. I cannot verify calorie counts or filter by them. Would you like to search by cuisine, price or another available preference?','clarify')
                    if t in ('review my cart','review cart','preview order','checkout'):return await preview()
                    if re.search(r'\b(?:reviews|customer ratings|restaurant reviews|rate and review|rate a restaurant)\b',t):
                        return await reply("You can view customer reviews in Explore using Rate & Review. To write a review, choose a delivered order. I haven't changed your cart.")
                    if re.search(r'\bmenu\b|\bwhat (?:does|do) .+ serve\b|\bwhat (?:can i|get|is) .+ (?:at|from)\b',t) and not re.search(r'\b(?:order|add|buy|swap)\b',t):
                        matches=restaurant_mentions(t)
                        if not matches:
                            target=re.search(r'\bmenu\s+(?:of|from|for|at)\s+(.+?)(?:\s+(?:under|below|without)\b|[?.!]*$)',t)
                            if target:
                                name=target[1].strip().rstrip("?!.")
                                matches=[r for r in c.RESTAURANTS.values() if name in r['name'].lower() and r['city']==p.city]
                        matches=[r for r in matches if r['city']==p.city]
                        if len(matches)!=1:
                            if matches:return await reply('Which restaurant did you mean: '+', '.join(r['name'] for r in matches[:8])+'?','clarify')
                            return await reply(f'Which restaurant in {p.city} would you like to see the menu for? Use its full catalogue name or restaurant ID. Nothing was added.','clarify')
                        r=matches[0];menu=await call('get_menu',restaurant_id=r['id'])
                        exclusions=c.allergen_keys(state.get('allergens',[]))
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(stated.get('diet','nonveg'),state.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        cap=stated.get('budget',p.budget)
                        eligible=[d for d in menu['dishes'] if c.compatible(c.DISHES[d['id']],p,exclusions,diet) and d['price']<=cap and d['eta_minutes']<=stated.get('max_eta',10**9) and stated.get('min_spice',0)<=d['spice_level']<=stated.get('max_spice',5)]
                        if not eligible:return await reply(f"No dishes on {r['name']}'s menu match your restrictions and ₹{cap} budget. Nothing was added.",'no_match')
                        status='Open' if menu['restaurant']['is_open'] else 'Closed — ordering unavailable'
                        lines='\n'.join(f"{d['name']} · ₹{d['price']} · {d['eta_minutes']} min ({d['id']})" for d in eligible)
                        picks=[{'dish':d,'restaurant':r['name']} for d in eligible] if menu['restaurant']['is_open'] else []
                        if picks:
                            state['alternative_offer']={'ids':[d['id'] for d in eligible],'limits':{**{k:stated[k] for k in ('max_eta','min_spice','max_spice') if k in stated},'diet':diet,'allergens':sorted(exclusions),'budget':cap,'quantity':1}}
                        return await reply(f"{r['name']} — {status}. Menu matching your preferences and ₹{cap} per-dish budget:\n"+lines+"\nNothing has been added. Select a dish to prepare a preview.",'discovery',picks=picks)
                    if t in ('no','no thanks','not now'):
                        state.pop('alternative_offer',None)
                        return await reply("No problem. I've kept your cart for later. Nothing has been ordered.")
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
                    requests=multiple_dishes(t)
                    if requests:
                        if len(requests)>13 or any(not 1<=q<=99 for _,q in requests):
                            return await reply('Choose up to 13 dish lines, with 1–99 servings per dish. Nothing was changed.','clarify')
                        if any(re.search(r'\b(?:or|not|instead|maybe)\b',name) for name,_ in requests):
                            return await reply('Which dishes should I include? Please list only the items you want. Nothing was changed.','clarify')
                        adding=bool(re.match(r'^(?:please\s+)?add\b',t))
                        old=state.get('constraints',{}) if adding else {}
                        priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                        diet=max(state.get('diet','nonveg'),stated.get('diet','nonveg'),key=priority.get)
                        state['diet']=diet
                        exclusions=sorted(c.allergen_keys(state.get('allergens',[])))
                        quantity=sum(q for _,q in requests)
                        existing_quantity=sum(x['quantity'] for x in cart['items']) if adding else 0
                        existing_total=cart['total'] if adding else 0
                        explicit=stated.get('budget',old.get('budget'))
                        budget=explicit if explicit is not None else p.budget*(quantity+existing_quantity)
                        if not isinstance(budget,int) or not 1<=budget<=10000000 or budget<=existing_total:
                            return await reply('Please provide a positive total budget that covers your existing cart. Nothing was changed.','clarify')
                        remaining=budget-existing_total
                        args={k:stated[k] for k in ('cuisine','max_eta','min_spice','max_spice') if k in stated}
                        if 'max_eta' in old:args.setdefault('max_eta',old['max_eta'])
                        choices=[];missing=[]
                        for name,qty in requests:
                            max_price=remaining//qty if explicit is not None else min(remaining//qty,p.budget)
                            found=(await call('search_restaurants',city=p.city,query=stated.get('restaurant',name),max_price=max_price,diet=diet,allergens=exclusions,limit=50,**args))['restaurants']
                            candidates=[(r,d) for r in found for d in r['dishes'] if name in d['name'].lower() and (not stated.get('restaurant_id') or r['id']==stated['restaurant_id']) and (not stated.get('restaurant') or stated['restaurant'].lower() in r['name'].lower())]
                            if not candidates:missing.append(name);continue
                            # Prefer exact dish names, then rating, but preserve price alternatives.
                            candidates.sort(key=lambda rd:(rd[1]['name'].split(' (')[0].lower()!=name,-rd[1]['rating'],rd[1]['price'],rd[1]['eta_minutes'],rd[1]['id']))
                            choices.append((name,qty,candidates))
                        if missing:
                            available=', '.join((str(q)+' × ' if q>1 else '')+name for name,q,_ in choices)
                            msg="I couldn't find eligible "+', '.join(missing)+f" in {p.city}'s catalogue within your restrictions and budget. "
                            if available:
                                suggestion="Order "+' and '.join((str(q)+' ' if q>1 else '')+name for name,q,_ in choices)
                                if stated.get('restaurant'):suggestion+=' from '+stated['restaurant']
                                if explicit is not None:suggestion+=f' under ₹{budget:,}'
                                if 'max_eta' in args:suggestion+=f' within {args["max_eta"]} minutes'
                                msg+="I did find "+available+". If you'd like those instead, say: "+suggestion+'. ' 
                            return await reply(msg+'I have not changed your cart or placed an order.','no_match')
                        minimum=[min(d['price']*qty for _,d in candidates) for _,qty,candidates in choices]
                        if sum(minimum)>remaining:
                            return await reply(f"The cheapest matching combination totals ₹{sum(minimum)+existing_total:,}, above your ₹{budget:,} budget. Would you like a higher budget or fewer dishes? Nothing was changed.",'clarify')
                        planned=[];selected_dishes=[];available_budget=remaining
                        for i,(name,qty,candidates) in enumerate(choices):
                            allowance=available_budget-sum(minimum[i+1:])
                            r,d=next((r,d) for r,d in candidates if d['price']*qty<=allowance)
                            planned.append({'dish_id':d['id'],'quantity':qty})
                            selected_dishes.append((r,d));available_budget-=d['price']*qty
                        if not stated.get('restaurant'):
                            rules={'max_total':budget,'allergens':exclusions,'diet':diet}
                            if 'max_eta' in args:rules['max_eta']=args['max_eta']
                            constraints={**stated,'budget':budget,'allergens':exclusions,'diet':diet,**({'max_eta':args['max_eta']} if 'max_eta' in args else {})}
                            plans=[]
                            # Offer restaurants which can fulfil every line, with budget feasibility.
                            common=set.intersection(*(set(r['id'] for r,d in candidates) for _,_,candidates in choices))
                            for rid in sorted(common):
                                groups=[(q,[(r,d) for r,d in candidates if r['id']==rid]) for _,q,candidates in choices]
                                mins=[min(d['price']*q for r,d in ds) for q,ds in groups]
                                if sum(mins)>remaining:continue
                                left=remaining;plan=[]
                                for i,(q,ds) in enumerate(groups):
                                    r,d=next((r,d) for r,d in ds if d['price']*q<=left-sum(mins[i+1:]))
                                    plan.append((r,d,q));left-=q*d['price']
                                plans.append(plan)
                            plans.sort(key=lambda plan:(-plan[0][0]['rating'],sum(d['price']*q for r,d,q in plan),max(d['eta_minutes'] for r,d,q in plan)))
                            # Offer the previously ranked feasible mixed basket and alternative
                            # baskets when not every restaurant can supply every dish.
                            base=[(r,d,q) for (r,d),(_,q,_) in zip(selected_dishes,choices)]
                            seen={tuple(d['id'] for r,d,q in plan) for plan in plans}
                            def add_plan(plan):
                                ids=tuple(d['id'] for r,d,q in plan)
                                if ids not in seen and sum(d['price']*q for r,d,q in plan)<=remaining:
                                    seen.add(ids);plans.append(plan)
                            add_plan(base)
                            for i,(_,q,candidates) in enumerate(choices):
                                for r,d in candidates:
                                    if r['id']==base[i][0]['id']:continue
                                    variant=list(base);variant[i]=(r,d,q);add_plan(variant)
                                    if len(plans)>=6:break
                                if len(plans)>=6:break
                            return await offer_orders(cart,plans[:6],rules,constraints,'add_many' if adding else 'replace_all')
                        for r,d in selected_dishes:
                            menu=await call('get_menu',restaurant_id=r['id'])
                            if not any(x['id']==d['id'] for x in menu['dishes']):
                                return await reply(f"{d['name']} is no longer available. Nothing was changed.",'no_match')
                        rules={'max_total':budget,'allergens':exclusions,'diet':diet}
                        if 'max_eta' in args:rules['max_eta']=args['max_eta']
                        await call('add_to_cart',**planned[0],action='add_many' if adding else 'replace_all',additional_items=planned[1:],**rules)
                        state['constraints']={**stated,'budget':budget,'allergens':exclusions,'diet':diet,**({'max_eta':args['max_eta']} if 'max_eta' in args else {})}
                        state.pop('alternative_offer',None)
                        return await preview()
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
                    offer=state.get('alternative_offer',{})
                    if selected:
                        for k,v in state.pop('suggestion_limits',{}).items():f.setdefault(k,v)
                        # A specific alternative is only selected by a user's explicit dish ID.
                        if selected[1].upper() in offer.get('ids',[]):
                            if not re.match(r'^(?:please )?order\b',t):
                                state['alternative_offer']=offer
                                return await reply('To choose this alternative, say order dish followed by its ID. Nothing has changed.','clarify')
                            if offer.get('minimum_budget') and f.get('budget',0)<offer['minimum_budget']:
                                state['alternative_offer']=offer
                                return await reply(f"That option costs at least ₹{offer['minimum_budget']:,}. Please state a new budget explicitly if you want it. Nothing has changed.",'clarify')
                    if offer:
                        # Keep the original restrictions even when the customer types the
                        # dish name instead of clicking the suggested ID.
                        for k,v in offer['limits'].items():f.setdefault(k,v)
                    discovery=not re.search(r'\b(order|add|swap|get me|buy)\b',t) and discovery_sort(t) is not None
                    f,cost,used=(f,0,False) if selected or discovery else await llm_plan(text,f,state)
                    prior=state.get('constraints',{})
                    old_allergens=state.get('allergens',[])
                    f['allergens']=sorted(set(old_allergens)|c.allergen_keys(x for x in f.get('allergens',[]) if isinstance(x,str)))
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
                        sort=discovery_sort(t) or 'rating'
                        args={k:f[k] for k in ('cuisine','diet','max_eta','min_spice','max_spice','allergens') if k in f}
                        args.update(max_price=f.get('budget',p.budget),sort_by=sort,limit=5)
                        if f.get('restaurant'):args['query']=f['restaurant']
                        elif f.get('query') and not re.search(r'\b(restaurant|restaurants|best seller|bestseller|recommend)\b',f['query'],re.I):args['query']=f['query']
                        if re.search(r'\b(?:fastest|quickest|shortest delivery|shortest eta)\b',t) and re.search(r'\b(?:slowest|longest delivery|longest eta)\b',t):
                            first=(await call('search_restaurants',**{**args,'sort_by':'fastest','limit':1}))['restaurants']
                            last=(await call('search_restaurants',**{**args,'sort_by':'slowest','limit':1}))['restaurants']
                            if not first or not last:return await reply('No matching open restaurants to compare.','no_match')
                            a,b=first[0],last[0]
                            return await reply(f"Fastest: {a['name']} · {a['eta_minutes']} min.\nSlowest: {b['name']} · {b['eta_minutes']} min.\nEstimated using each restaurant's earliest matching dish. Nothing added to your cart.",'discovery',restaurants=[a,b])
                        results=(await call('search_restaurants',**args))['restaurants']
                        if f.get('restaurant_id'):results=[r for r in results if r['id']==f['restaurant_id']]
                        if not results:return await reply('No matching open restaurants within your saved preferences and budget. Would you like to change your search?','no_match')
                        basis='your saved coordinates' if p.lat is not None and p.lng is not None else 'the city centre (set delivery coordinates for a more accurate result)'
                        lines=[]
                        for r in results:
                            d=r['dishes'][0]
                            label=f"{d['simulated_sales']} simulated servings ordered" if sort=='bestsellers' and d['simulated_sales'] else 'earliest matching ETA' if sort in ('fastest','slowest') else 'matching pick'
                            lines.append(f"{r['name']} · ★ {r['rating']:.1f} · {r['distance_km']:.2f} km — {d['name']}, ₹{d['price']}, {d['eta_minutes']} min ({label}; dish ★ {d['rating']:.1f})")
                        heading={'lowest_rating':'Lowest catalogue ratings among matching open restaurants. This is a rating proxy, not a count of recommendations.','rating':'Highest catalogue ratings among matching open restaurants.','fastest':'Fastest estimated delivery among matching open restaurants.','slowest':'Slowest estimated delivery among matching open restaurants, comparing each restaurant’s earliest matching ETA.','distance':'Closest matching open restaurants. Distance is from '+basis+'.','bestsellers':'Bestseller rankings use simulated orders, with ratings as a fallback.'}[sort]
                        return await reply(heading+' No items were added.\n'+'\n'.join(lines),'discovery',restaurants=results)
                    if not selected and not discovery_sort(t) and not any(k in f for k in ('query','cuisine','restaurant','dessert','min_spice','max_spice','diet','budget','max_eta')) and not f.get('allergens') and not any(x in t for x in ('lunch','dinner','breakfast','meal','snack')):
                        return await reply('Of course. What are you in the mood for, or how much would you like to spend?','clarify')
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
                    allergens=c.allergen_keys(p.allergens+f.get('allergens',[]))
                    if ('prawn' in query and 'shellfish' in allergens) or ('egg' in query and 'egg' in allergens):
                        return await reply("That dish conflicts with your saved allergy, so I won't add it. Would you like me to find an alternative that matches your restrictions?",'refused')
                    args={k:f[k] for k in ('cuisine','diet','max_eta','min_spice','max_spice','allergens') if k in f}
                    args['max_price']=remaining//qty
                    if query and 'swap' not in t:args['query']=query
                    if f.get('dessert'):args['cuisine']='desserts'
                    if f.get('restaurant'):args['query']=f['restaurant']
                    if selected:args['query']=selected[1].upper()
                    if not selected and discovery_sort(t):args['sort_by']=discovery_sort(t)
                    res=await call('search_restaurants',**args)
                    found=[(r,d) for r in res['restaurants'] for d in r['dishes'] if (not f.get('restaurant_id') or selected or r['id']==f['restaurant_id']) and (not f.get('restaurant') or selected or (f['restaurant'].lower() in r['name'].lower() and (not query or query in d['name'].lower())))]
                    if 'swap' in t:found=[(r,d) for r,d in found if d['id']!=line['dish']['id'] and 'paneer' not in d['name'].lower()]
                    if f.get('dessert'):found=[(r,d) for r,d in found if d['name'].split(' (')[0].lower() in DESSERTS]
                    if not found:
                        # Suggestions are read-only. Never change delivery city, relax safety,
                        # substitute a requested item silently, or count this as exact fulfillment.
                        alternatives=[]; note=None
                        if not selected and 'swap' not in t and not t.startswith('add '):
                            fallback={k:v for k,v in args.items() if k not in ('query','sort_by')}
                            fallback['limit']=30
                            if f.get('restaurant'):
                                if query:fallback['query']=query
                                note=f"I couldn't find an eligible menu for {f['restaurant']} in {p.city}. Here are other restaurants to consider, not the requested restaurant."
                            elif f.get('dessert'):
                                fallback.pop('cuisine',None)
                                if f.get('cuisine') and f['cuisine']!='desserts':fallback['cuisine']=f['cuisine']
                                note=f"I couldn't find a matching dessert in {p.city}. These are savoury alternatives, not desserts."
                            elif query and 'biryani' in query:
                                ingredient=next((x for x in ('paneer','chicken','mutton','egg') if re.search(r'\b'+x+r'\b',query)),None)
                                if ingredient:
                                    if fallback.get('cuisine')=='biryani':fallback.pop('cuisine')
                                    fallback['query']=ingredient
                                    note=f"I couldn't find {query} in {p.city}. Here are other {ingredient} dishes, not biryani."
                            if note:
                                alt=await call('search_restaurants',**fallback)
                                seen=set()
                                for r,d in sorted(((r,d) for r in alt['restaurants'] for d in r['dishes']),key=lambda rd:(-rd[1]['rating'],rd[1]['price'],rd[1]['eta_minutes'])):
                                    base=d['name'].split(' (')[0].lower()
                                    if base in seen or (f.get('dessert') and base in DESSERTS):continue
                                    seen.add(base);alternatives.append({'dish':d,'restaurant':r['name'],'quantity':qty})
                                    if len(alternatives)==3:break
                                if alternatives:
                                    limits={k:f[k] for k in ('max_eta','min_spice','max_spice','diet','allergens') if k in f}
                                    limits.update(budget=budget,quantity=qty)
                                    state['alternative_offer']={'ids':[m['dish']['id'] for m in alternatives],'limits':limits}
                                    state.pop('suggestion_limits',None)
                                    lines='\n'.join(f"{qty} × {m['dish']['name']} · {m['restaurant']} · ₹{m['dish']['price']*qty:,} total" for m in alternatives)
                                    return await reply(note+' Nothing has been added or ordered. Select an alternative if you want a new preview.\n'+lines,'no_match',picks=alternatives)
                                # A separate, clearly over-budget proposal is never a pick.
                                # Only offer it with an explicitly stated new budget and dish ID.
                                if f.get('dessert') and f.get('budget') and p.budget>remaining//qty:
                                    wider=await call('search_restaurants',**{**fallback,'max_price':p.budget})
                                    eligible=[(r,d) for r in wider['restaurants'] for d in r['dishes'] if d['name'].split(' (')[0].lower() not in DESSERTS]
                                    if eligible:
                                        r,d=min(eligible,key=lambda rd:(rd[1]['price'],-rd[1]['rating'],rd[1]['eta_minutes']))
                                        total=d['price']*qty
                                        if total>budget:
                                            limits={k:f[k] for k in ('max_eta','min_spice','max_spice','diet','allergens') if k in f}
                                            limits.update(budget=budget,quantity=qty)
                                            state['alternative_offer']={'ids':[d['id']],'limits':limits,'minimum_budget':total}
                                            state.pop('suggestion_limits',None)
                                            return await reply(f"I couldn't find a matching dessert or savoury option under ₹{budget:,} in {p.city}. The lowest-priced eligible savoury option I found is {qty} × {d['name']} at ₹{total:,} from {r['name']}. That is over budget. If you'd like to change your budget and choose this instead, say: Order dish {d['id']} under ₹{total:,}. Nothing has been added or ordered.",'no_match',budget_option={'dish':d,'restaurant':r['name'],'quantity':qty,'total':total})
                        return await reply("I couldn't find a matching dish from an open restaurant within those preferences. I won't change your restrictions. Would you like to try a different dish or adjust your budget?",'no_match')
                    if args.get('sort_by')=='distance':key=lambda rd:(rd[0]['distance_km'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='bestsellers':key=lambda rd:(-rd[1]['simulated_sales'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='rating':key=lambda rd:(-rd[0]['rating'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='lowest_rating':key=lambda rd:(rd[0]['rating'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='fastest':key=lambda rd:(rd[1]['eta_minutes'],-rd[1]['rating'],rd[1]['price'])
                    elif args.get('sort_by')=='slowest':key=lambda rd:(-rd[0]['eta_minutes'],rd[1]['eta_minutes'],-rd[1]['rating'],rd[1]['price'])
                    else:key=lambda rd:(-rd[1]['rating'],rd[1]['price'],rd[1]['eta_minutes'])
                    r,d=sorted(found,key=key)[0]
                    if not selected and not stated.get('restaurant'):
                        by_restaurant={}
                        for rr,dd in sorted(found,key=key):by_restaurant.setdefault(rr['id'],(rr,dd))
                        ranked=sorted(by_restaurant.values(),key=lambda rd:(-rd[0]['rating'],rd[1]['price'],rd[1]['eta_minutes']))
                        # Respect explicit fastest/nearest/rating sorting preferences.
                        if args.get('sort_by'):ranked=sorted(by_restaurant.values(),key=key)
                        rules={'max_total':budget,'allergens':f.get('allergens',[])}
                        if f.get('diet'):rules['diet']=f['diet']
                        if f.get('max_eta') is not None:rules['max_eta']=f['max_eta']
                        return await offer_orders(cart,[[(rr,dd,qty)] for rr,dd in ranked[:6]],rules,f,'replace' if 'swap' in t else 'add_many' if t.startswith('add ') else 'replace_all',line['dish']['id'] if 'swap' in t else None)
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
                    state.pop('alternative_offer',None)
                    return await preview()
                except c.DomainError as e:return await reply(str(e),'error')
