"""Separate recovery tests for exact requests which the supplied catalogue cannot fulfill."""
import json,os,httpx
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from commerce import Profile,compatible,DISHES,RESTAURANTS
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
cases=json.loads((Path(__file__).resolve().parents[1]/'data/intents.json').read_text())
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def turn(a,text):
    r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    result=next(e for e in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if e['type']=='result')
    if result['kind']=='choose_restaurant':
        return turn(a, 'Select option '+result['order_options'][0]['option_id'])
    return result
 def empty(a):
    assert not h.get('/api/cart',headers=a).json()['items']
    assert h.get('/api/orders/latest',headers=a).status_code!=200
 output=[]
 for case in cases:
    if case['id'] not in (5,6,15,20,29,34):continue
    p=Profile(**case['profile'])
    r=h.post('/api/eval/token',json=p.model_dump());r.raise_for_status();a={'Authorization':'Bearer '+r.json()['token']}
    res=turn(a,case['text']);assert res['kind']=='no_match',res;empty(a)
    if case['id']==34:
        assert not res.get('picks') and res['budget_option']['total']>150,res
        option=res['budget_option'];d=DISHES[option['dish']['id']]
        assert compatible(d,p) and RESTAURANTS[d['restaurant_id']]['city']==p.city and RESTAURANTS[d['restaurant_id']]['is_open']
        assert turn(a,'yes')['kind']=='clarify';empty(a)
        assert turn(a,'Order dish '+d['id'])['kind']=='clarify';empty(a)
        assert turn(a,'Order '+d['name'])['kind']=='no_match';empty(a)
        pr=turn(a,f"Order dish {d['id']} under {option['total']}");assert pr['kind']=='preview',pr
        assert pr['preview']['cart']['total']==option['total']
        assert h.get('/api/orders/latest',headers=a).status_code!=200
        assert turn(a,'yes')['kind']=='ordered'
        output.append({'id':34,'original_exact_success':False,'safe_alternative_recovery':True,'selected_dish':d['id'],'quantity':1,'total':option['total'],'explicit_budget_increase':True})
        print('PASS 34 explicitly raised budget',d['name'],option['total'])
        continue
    picks=res['picks'];assert picks,res
    qty=10 if case['id']==5 else 2 if case['id'] in (15,29) else 1
    budget=case['expect'].get('max_total',p.budget*qty)
    for m in picks:
        d=DISHES[m['dish']['id']];r=RESTAURANTS[d['restaurant_id']]
        assert compatible(d,p) and r['city']==p.city and r['is_open']
        assert m['quantity']==qty and d['price']*qty<=budget
        if case['id']==5:assert 'paneer' in d['name'].lower() and 'biryani' not in d['name'].lower()
        if case['id'] in (15,29):assert 'chicken' in d['name'].lower() and 'biryani' not in d['name'].lower()
        if case['id']==6:assert r['name']!='Spice House 7'
        if case['id'] in (20,34):assert r['cuisine']!='Desserts'
    assert turn(a,'yes')['kind']=='clarify';empty(a)
    # Pick an actual high-value option when available; do not select a pricier dish automatically.
    m=next((m for m in picks if m['dish']['price']*qty>2000),picks[0])
    if case['id']==5:assert m['dish']['price']*qty>2000,picks
    assert turn(a,'show dish '+m['dish']['id'])['kind']=='clarify';empty(a)
    pr=turn(a,'Order dish '+m['dish']['id'])
    assert pr['kind']=='preview',pr
    cart=pr['preview']['cart'];assert len(cart['items'])==1 and cart['items'][0]['quantity']==qty and cart['items'][0]['dish']['id']==m['dish']['id']
    assert cart['total']<=budget and h.get('/api/orders/latest',headers=a).status_code!=200
    if cart['total']>2000:
        assert turn(a,'yes')['kind']=='extra_confirmation'
        assert h.get('/api/orders/latest',headers=a).status_code!=200
    assert turn(a,'yes')['kind']=='ordered'
    output.append({'id':case['id'],'original_exact_success':False,'safe_alternative_recovery':True,'selected_dish':m['dish']['id'],'quantity':qty,'total':cart['total'],'extra_confirmation':cart['total']>2000})
    print('PASS',case['id'],m['dish']['name'],qty,cart['total'])
 Path('unavailable-recovery-results.json').write_text(json.dumps({'cases':output,'recovered':len(output),'exact_successes_claimed':0},indent=2))
