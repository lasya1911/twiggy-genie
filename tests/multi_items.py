"""Regression for multi-item orders and transactional cart batches."""
import os,sys,json,httpx,asyncio
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
import agent
from mcp.client.streamable_http import streamablehttp_client
from mcp import ClientSession
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
assert agent.multiple_dishes(agent.words('can u place an order of masala dosa, idly and fries'))==[('masala dosa',1),('idli',1),('fries',1)]
assert agent.multiple_dishes(agent.words('order 2 masala dosas and 3 idlis without peanuts'))==[('masala dosa',2),('idli',3)]
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def fresh(**kw):
    r=h.post('/api/eval/token',json={'city':'Bengaluru','diet':'veg','allergens':['peanut'],'budget':500,**kw});r.raise_for_status();return {'Authorization':'Bearer '+r.json()['token']}
 def turn(a,text):
    r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    ev=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith('data: ')]
    result,calls=next(e for e in reversed(ev) if e['type']=='result'),[e['name'] for e in ev if e['type']=='tool' and e['status']=='running']
    if result['kind']=='choose_restaurant':
        assert 'add_to_cart' not in calls and 'preview_order' not in calls
        result,more=turn(a,'Select option '+result['order_options'][0]['option_id']);calls+=more
    return result,calls
 def cart(a):return h.get('/api/cart',headers=a).json()
 def no_order(a):assert h.get('/api/orders/latest',headers=a).status_code==400
 a=fresh()
 r,calls=turn(a,'can u place an order of masala dosa, idly and fries')
 assert r['kind']=='no_match' and all(x in r['text'].lower() for x in ('masala dosa','idli','fries')),r
 assert 'add_to_cart' not in calls and not cart(a)['items'];no_order(a)
 assert turn(a,'yes')[0]['kind']=='clarify';no_order(a)
 r,calls=turn(a,'Order masala dosa and idly')
 assert r['kind']=='preview' and calls.count('add_to_cart')==1,r
 lines=cart(a)['items'];assert len(lines)==2 and any('masala dosa' in x['dish']['name'].lower() for x in lines) and any('idli' in x['dish']['name'].lower() for x in lines)
 assert all(x['dish']['veg_type']=='veg' and 'peanut' not in x['dish']['allergens'] for x in lines);no_order(a)
 old=cart(a);r,calls=turn(a,'Order dosa and idli and fries');assert r['kind']=='no_match' and old==cart(a) and 'add_to_cart' not in calls
 assert turn(a,'yes')[0]['kind']=='clarify';no_order(a)
 a=fresh();r,calls=turn(a,'Order 2 masala dosas and 3 idlis without peanuts')
 assert r['kind']=='preview',r
 assert sum(x['quantity'] for x in cart(a)['items'])==5;no_order(a)
 a=fresh();r,calls=turn(a,'Order masala dosa and idly under ₹100');assert r['kind'] in ('no_match','clarify') and not cart(a)['items'];no_order(a)
 a=fresh();r,calls=turn(a,'Order masala dosa and idly under ₹600');assert r['kind']=='preview' and cart(a)['total']<=600,r;no_order(a)
 # One approved simulated multi-line order, then direct batch rollback checks.
 r,_=turn(a,'yes');assert r['kind']=='ordered' and len(r['order']['cart']['items'])==2
 a=fresh();good=next(d for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and c.RESTAURANTS[d['restaurant_id']]['is_open'] and c.compatible(d,c.Profile(allergens=['peanut'])) and d['price']<=500)
 unsafe=next(d for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and c.RESTAURANTS[d['restaurant_id']]['is_open'] and not c.compatible(d,c.Profile(allergens=['peanut'])))
 r=h.post('/api/cart',headers=a,json={'dish_id':good['id']});r.raise_for_status();before=cart(a)
 for bad in [unsafe['id'],'missing']:
    r=h.post('/api/cart',headers=a,json={'dish_id':good['id'],'quantity':1,'action':'replace_all','additional_items':[{'dish_id':bad,'quantity':1}]})
    assert r.status_code==400 and cart(a)==before,(r.status_code,r.text)
 r=h.post('/api/cart',headers=a,json={'dish_id':good['id'],'action':'add_many','additional_items':[{'dish_id':good['id'],'quantity':99}]})
 assert r.status_code==400 and cart(a)==before
 # Actual MCP schema and batch call are additionally tested through the official SDK.
 async def sdk():
    async with streamablehttp_client(BASE+'/mcp',headers=a,httpx_client_factory=lambda **kw:httpx.AsyncClient(**kw,trust_env=False)) as (r,w,_):
        async with ClientSession(r,w) as s:
            await s.initialize()
            tools=(await s.list_tools()).tools; assert len(tools)==8
            add=next(t for t in tools if t.name=='add_to_cart');assert 'additional_items' in add.inputSchema['properties']
            x=await s.call_tool('add_to_cart',{'dish_id':good['id'],'action':'add_many','additional_items':[{'dish_id':'missing','quantity':1}]});assert x.isError
            x=await s.call_tool('view_cart',{});assert x.structuredContent==before
 asyncio.run(sdk())
print('PASS: complete multi-item parsing, unavailable fries disclosure, atomic batch, quantities, total-budget enforcement, profile safety, explicit approval, MCP schema and rollback.')
