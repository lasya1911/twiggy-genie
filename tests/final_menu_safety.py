"""Regression checks for profile aliases, budget phrases and named restaurant menus."""
import os,sys,json,httpx
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def fresh(**p):
    r=h.post('/api/eval/token',json={'city':'Bengaluru','diet':'veg','budget':500,**p});r.raise_for_status()
    return {'Authorization':'Bearer '+r.json()['token']}
 def turn(a,text):
    r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    result=next(e for e in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if e['type']=='result')
    if result['kind']=='choose_restaurant':
        return turn(a, 'Select option '+result['order_options'][0]['option_id'])
    return result
 def empty(a):assert not h.get('/api/cart',headers=a).json()['items']
 for alias,canonical in [('cashew','tree_nut'),('lactose','dairy'),('prawn','shellfish'),('nuts','peanut'),('nuts','tree_nut'),('peanut allergy','peanut')]:
    d=next(d for d in c.DISHES.values() if canonical in c.actual_allergens(d) and c.RESTAURANTS[d['restaurant_id']]['is_open'])
    a=fresh(city=c.RESTAURANTS[d['restaurant_id']]['city'],diet='nonveg',allergens=[alias],budget=1000)
    assert h.post('/api/cart',headers=a,json={'dish_id':d['id']}).status_code==400,(alias,d)
    empty(a)
 a=fresh(allergens=['sesame']);assert not h.get('/api/restaurants',headers=a).json()['restaurants'];empty(a)
 a=fresh();assert turn(a,'Order dosa without sesame')['kind'] in ('no_match','clarify','refused');empty(a)
 for phrase in ('My budget is ₹300, order spicy food','I only have ₹300, order spicy food','Order spicy food, no more than ₹300'):
    a=fresh();r=turn(a,phrase);assert r['kind']=='preview' and r['preview']['cart']['total']<=300,(phrase,r)
 a=fresh(allergens=['peanut'])
 r=turn(a,'Show menu of Sweet Corner 85');assert r['kind']=='discovery' and r['picks'],r;empty(a)
 assert all(m['dish']['restaurant_id']=='R085' and 'peanut' not in m['dish']['allergens'] for m in r['picks'])
 d=r['picks'][0]['dish'];assert turn(a,'yes')['kind']=='clarify';empty(a)
 r=turn(a,'Order dish '+d['id']);assert r['kind']=='preview' and r['preview']['cart']['items'][0]['dish']['id']==d['id']
 a=fresh(allergens=['peanut']);r=turn(a,'Order dosa from Sweet Corner 85');assert r['kind']=='preview' and all(i['dish']['restaurant_id']=='R085' and 'dosa' in i['dish']['name'].lower() for i in r['preview']['cart']['items']),r
 a=fresh();r=turn(a,'Show menu of restaurant R031');assert r['kind']=='discovery' and all(i['dish']['restaurant_id']=='R031' for i in r['picks']),r;empty(a)
 a=fresh();r=turn(a,'Show menu of restaurant R013');assert r['kind'] in ('discovery','no_match') and not r.get('picks');empty(a)
 a=fresh();r=turn(a,'Show menu of');assert r['kind']=='clarify';empty(a)
 print('PASS: profile aliases, unknown allergens, alternate budget wording, read-only menus, exact restaurant and dish, closed restaurant, explicit selection.')
