"""Regression cases found during the final audit; run against a fresh test instance."""
import os, json, httpx, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from commerce import DISHES, RESTAURANTS, actual_allergens
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
def main():
    with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
        def user(budget=500,allergens=None):
            r=h.post('/api/eval/token',json={'diet':'veg','city':'Bengaluru','budget':budget,'allergens':allergens or []})
            r.raise_for_status();return {'Authorization':'Bearer '+r.json()['token']}
        def turn(a,text):
            r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
            result=next(e for e in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if e['type']=='result')
            if result['kind']=='choose_restaurant':
                return turn(a, 'Select option '+result['order_options'][0]['option_id'])
            return result
        def edit(a,**data):return h.post('/api/cart',headers=a,json=data)
        def cart(a):return h.get('/api/cart',headers=a).json()
        peanut=next(d for d in DISHES.values() if 'peanut' in actual_allergens(d) and d['veg_type']=='veg' and RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and RESTAURANTS[d['restaurant_id']]['is_open'] and d['price']<=500)
        a=user()
        assert turn(a,'order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian')['kind']=='preview'
        assert turn(a,'make it two')['kind']=='clarify'
        before=cart(a)
        result=turn(a,'add dish '+peanut['id']+' ('+peanut['name']+')')
        assert result['kind']!='preview'
        assert not any('peanut' in x['dish']['allergens'] for x in cart(a)['items'])
        assert edit(a,dish_id=peanut['id'],quantity=1).status_code==400
        assert edit(a,dish_id='D2114',quantity=2,action='set').status_code==400
        assert cart(a)==before
        assert turn(a,'make it two under 600')['kind']=='preview'
        assert cart(a)['total']==544
        a=user(100)
        assert edit(a,dish_id='D2114',quantity=1).status_code==400
        assert edit(a,dish_id='D2114',quantity=1,max_total=300).status_code==200
        a=user()
        zero=turn(a,'order 0 idli sambar');assert zero['kind']=='clarify' and not cart(a)['items']
        result=turn(a,'order paneer under 500')
        assert result['kind'] in ('preview','no_match')
        if result['kind']=='preview':
            assert 'paneer' in result['preview']['cart']['items'][0]['dish']['name'].lower()
        a=user()
        assert turn(a,'Order dish D2114 (Mysore Masala Dosa from Sweet Corner 85)')['kind']=='preview'
        assert turn(a,'yes')['kind']=='ordered'
        assert turn(a,"please don't cancel my order")['kind']!='cancelled'
        assert h.get('/api/orders/latest',headers=a).json()['status']!='CANCELLED'
        assert turn(a,'cancel my order')['kind']=='cancelled'
        a=user()
        # Later restrictions cannot be bypassed by a generic review.
        assert edit(a,dish_id=peanut['id'],quantity=1).status_code==200
        result=turn(a,'make it two, no peanuts')
        assert result['kind']!='preview' and cart(a)['items'][0]['quantity']==1
        assert turn(a,'review my cart')['kind']=='clarify'
        result=turn(a,'no peanuts')
        if result['kind']=='preview':
            assert not any('peanut' in x['dish']['allergens'] for x in result['preview']['cart']['items'])
        assert not any('peanut' in x['dish']['allergens'] for x in cart(a)['items']) or turn(a,'review my cart')['kind']=='clarify'
        print('PASS: multi-turn allergy, explicit total budget, direct-cart default budget, zero quantity, named ingredient, negated cancellation, explicit cancellation, review safety.')
if __name__=='__main__':main()
