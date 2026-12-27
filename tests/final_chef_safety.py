"""Regression tests for mixed exclusions, budget/city constraints and read-only price enquiries."""
import os,sys,json,httpx
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
import agent
assert c.allergen_keys(['peanut and gluten','dairy/egg'])=={'peanut','gluten','dairy','egg'}
assert set(agent.parse('I have peanut and dairy allergies, order dosa')['allergens'])=={'peanut','dairy'}
assert set(agent.parse('order dosa without peanuts, gluten and dairy')['allergens'])=={'peanut','gluten','dairy'}
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def fresh(**kw):
    r=h.post('/api/eval/token',json={'city':'Hyderabad','diet':'veg','budget':500,**kw});r.raise_for_status();return {'Authorization':'Bearer '+r.json()['token']}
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
 for phrase in ("I'm allergic to peanuts and sesame, order masala dosa","order dosa with no peanut or sesame","I'm allergic to pistachios and fish, order dosa","I'm allergic to peanuts and kiwi, order dosa","no onions, order masala dosa"):
    a=fresh();r,calls=turn(a,phrase);assert r['kind']=='refused' and 'add_to_cart' not in calls,(phrase,r);assert not cart(a)['items'];no_order(a)
    assert turn(a,'yes')[0]['kind']=='clarify';no_order(a)
 a=fresh();r,calls=turn(a,'Order something spicy without peanuts and dairy')
 assert r['kind'] in ('preview','no_match'),r
 assert all(not set(x['dish']['allergens'])&{'peanut','dairy'} for x in cart(a)['items'])
 no_order(a)
 a=fresh(allergens=['peanut and gluten']);r=h.get('/api/restaurants',headers=a).json()
 assert r['restaurants'] and all(not set(d['allergens'])&{'peanut','gluten'} for x in r['restaurants'] for d in x['dishes'])
 for phrase in ('order something spicy not more than ₹100','order something spicy no higher than ₹300','order something spicy not over ₹300'):
    a=fresh();r,_=turn(a,phrase);assert r['kind'] in ('preview','no_match'),(phrase,r);assert cart(a)['total']<=int(phrase.split('₹')[1]);no_order(a)
 for phrase in ('order dosa in Mumbai','show top rated restaurants in Mumbai','show menu of restaurant R085 in Bengaluru','order dosa in Bangalore'):
    a=fresh();r,calls=turn(a,phrase);assert r['kind']=='clarify' and 'add_to_cart' not in calls and not cart(a)['items'],(phrase,r);no_order(a)
 a=fresh()
 for phrase in ('what is the price of masala dosa','How much does masala dosa cost?','Show me dosa'):
    r,calls=turn(a,phrase);assert r['kind']=='discovery' and r.get('picks') and 'add_to_cart' not in calls,(phrase,r);assert not cart(a)['items'];no_order(a)
 r,_=turn(a,'Order dish '+r['picks'][0]['dish']['id']);assert r['kind']=='preview'
 c1=cart(a);r,calls=turn(a,'what is the price of masala dosa');assert r['kind']=='discovery' and c1==cart(a) and 'add_to_cart' not in calls
 assert turn(a,'yes')[0]['kind']=='clarify';no_order(a)
print('PASS: multiple known/unknown allergies, compound profile, budget variants, cross-city requests, price browsing, menu choice and stale approval.')
