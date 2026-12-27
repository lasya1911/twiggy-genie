"""Live HTTP regression checks for optional features (run on fresh local instance)."""
import json,os,httpx,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
from extras import meal_period
from datetime import datetime
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def user(**kw):
    r=h.post('/api/eval/token',json={'diet':'veg','city':'Bengaluru','budget':500,**kw});r.raise_for_status()
    return {'Authorization':'Bearer '+r.json()['token']}
 def post(a,path,data=None,code=200):
    r=h.post(path,headers=a,json=data);assert r.status_code==code,(path,r.status_code,r.text);return r.json()
 def get(a,path,code=200):
    r=h.get(path,headers=a);assert r.status_code==code,(path,r.status_code,r.text);return r.json()
 def turn(a,text):
    r=post_chat=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    result=next(x for x in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if x['type']=='result')
    if result['kind']=='choose_restaurant':
        return turn(a, 'Select option '+result['order_options'][0]['option_id'])
    return result
 a,b,z=user(allergens=['peanut']),user(),user(city='Pune')
 # No memory sharing; no mutation from recommendation.
 assert turn(a,'Show my usual order')['kind']=='no_match'
 p=turn(a,'Mujhe kuch teekha chahiye, 300 ke andar, 30 minute mein, bina moongfali, main veg hoon')
 assert p['kind']=='preview',p
 cart=p['preview']['cart'];assert cart['total']<=300 and cart['eta_minutes']<=30 and cart['items'][0]['dish']['spice_level']>=4
 assert all('peanut' not in l['dish']['allergens'] for l in cart['items'])
 assert get(a,'/api/orders/latest',400)
 assert turn(a,'haan ji')['kind']=='ordered'
 did=cart['items'][0]['dish']['id']
 assert turn(a,'Show my usual order')['picks'][0]['dish']['id']==did
 assert turn(b,'Show my usual order')['kind']=='no_match'
 assert not get(a,'/api/cart')['items']
 assert turn(a,'mera order cancel mat karo')['kind']!='cancelled'
 assert turn(a,'What should I eat now?')['kind'] in ('discovery','no_match')
 assert not get(a,'/api/cart')['items']
 assert [meal_period(datetime(2026,12,25,i))[0] for i in (8,13,17,21)]==['breakfast','lunch','evening snack','dinner']
 # Shared group: link + membership, safety, isolation, host-only import, no placement or reusable confirmations.
 g=post(a,'/api/groups',{'budget':600});path='/api/groups/'+g['code']
 get(b,path,400);post(z,path+'/join',code=400);post(b,path+'/join')
 post(b,path+'/items',{'dish_id':did,'quantity':1})
 peanut=next(d['id'] for d in c.DISHES.values() if d['veg_type']=='veg' and 'peanut' in c.actual_allergens(d) and c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and c.RESTAURANTS[d['restaurant_id']]['is_open'] and d['price']<=500)
 post(b,path+'/items',{'dish_id':peanut,'quantity':1},400)
 post(b,path+'/items',{'dish_id':did,'quantity':99},400)
 post(b,path+'/import',code=400)
 assert not get(b,'/api/cart')['items']
 assert not get(a,'/api/cart')['items']
 result=post(a,path+'/import');assert result['items'][0]['dish']['id']==did
 post(a,path+'/import',code=400);post(b,path+'/items',{'dish_id':did,'quantity':2},400)
 assert turn(a,'review my cart')['kind']=='preview'
 assert turn(a,'no')['kind']=='message'
 print('PASS: Hinglish allergy/budget/ETA/confirmation, negative cancellation, private usual, time-based recommendation, group auth, shared budget, host allergy, membership and import/replay.')
