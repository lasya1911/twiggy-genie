"""Regression: city browsing must be filtered, read-only and selectable."""
import os, sys, json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
import httpx
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
    def fresh(city='Bengaluru',**kwargs):
        r=h.post('/api/eval/token',json={'city':city,'diet':'veg','allergens':['peanut'],'budget':500,**kwargs})
        r.raise_for_status();return {'Authorization':'Bearer '+r.json()['token']}
    def turn(a,text):
        r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
        events=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith('data: ')]
        result,calls=next(e for e in reversed(events) if e['type']=='result'),[e['name'] for e in events if e['type']=='tool' and e['status']=='running']
        if result['kind']=='choose_restaurant':
            assert 'add_to_cart' not in calls and 'preview_order' not in calls
            result,more=turn(a,'Select option '+result['order_options'][0]['option_id']);calls+=more
        return result,calls
    def cart(a):return h.get('/api/cart',headers=a).json()
    for city in c.CITIES:
        a=fresh(city);r,calls=turn(a,'what r the available restaurants in the city')
        assert r['kind']=='discovery' and r['restaurants'],(city,r)
        assert set(calls)=={'search_restaurants','view_cart'},calls
        assert all(x['city']==city and x['is_open'] and all(d['veg_type']=='veg' and 'peanut' not in d['allergens'] and d['price']<=500 for d in x['dishes']) for x in r['restaurants'])
        assert not cart(a)['items']
        assert h.get('/api/orders/latest',headers=a).status_code==400
    a=fresh()
    for phrase in ('Show restaurants','List open restaurants','Which restaurants are available near me?','Which restaurants can I order from?','Show South Indian restaurants under 300','Restaurants in Bengaluru'):
        r,calls=turn(a,phrase)
        assert r['kind']=='discovery' and r['restaurants'],(phrase,r)
        assert 'add_to_cart' not in calls
        if '300' in phrase:assert all(d['price']<=300 for x in r['restaurants'] for d in x['dishes'])
    assert turn(a,'show restaurants in Mumbai')[0]['kind']=='clarify'
    r,_=turn(a,'Show restaurants in Bangalore');rid=r['restaurants'][0]['id']
    assert turn(a,'Show menu of restaurant '+rid)[0]['kind']=='discovery'
    assert not cart(a)['items']
    assert turn(a,'yes')[0]['kind']=='clarify'
    r,_=turn(a,'Masala dosa without peanuts')
    assert r['kind']=='preview'
    before=cart(a)
    r,_=turn(a,'what r the available restaurants in the city')
    assert r['kind']=='discovery' and cart(a)==before
    assert turn(a,'yes')[0]['kind']=='clarify'
    assert h.get('/api/orders/latest',headers=a).status_code==400
print('PASS: six-city restaurant listing, read-only search, filters, menu selection, foreign city clarification, cart preservation and no stale approval.')
