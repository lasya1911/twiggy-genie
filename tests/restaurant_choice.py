"""Restaurant attribution and revision-bound choice through actual HTTP chat."""
import json, os, httpx
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,timeout=60,trust_env=False) as h:
    token=h.post('/api/eval/token',json={'city':'Bengaluru','diet':'veg','allergens':['peanut'],'budget':500}).json()['token']
    a={'Authorization':'Bearer '+token}
    def turn(t):
        r=h.post('/api/chat',headers=a,json={'text':t});r.raise_for_status()
        es=[json.loads(l[6:]) for l in r.text.splitlines() if l.startswith('data: ')]
        return next(e for e in reversed(es) if e['type']=='result')
    def cart():return h.get('/api/cart',headers=a).json()
    r=turn('Order dosa and idli');assert r['kind']=='choose_restaurant',r
    assert not cart()['items']
    r=turn('Select option '+r['order_options'][0]['option_id']);assert r['kind']=='preview',r
    original=cart();assert len(original['items'])==2
    for x in original['items']:
        assert x['dish']['restaurant_name'] in r['text'] and x['dish']['restaurant_rating']>=0
    assert turn('Change restaurant')['kind']=='clarify'
    assert cart()==original
    assert turn('yes')['kind']=='clarify'
    # Find an item that has a matching alternative; preserve the other line.
    for l in original['items']:
        source=l['dish']['id']
        result=turn('Change restaurant for dish '+source)
        assert result['kind']=='restaurant_choice',result
        assert cart()==original
        options=result['restaurant_options']
        assert options[0]['recommended'] and all(x['quantity']==l['quantity'] for x in options)
        alt=next((x for x in options if x['dish']['restaurant_id']!=l['dish']['restaurant_id']),None)
        if alt:break
    assert alt, result
    # An offered choice becomes invalid after a cart edit.
    edit=h.post('/api/cart',headers=a,json={'dish_id':source,'quantity':l['quantity'],'action':'set'});edit.raise_for_status()
    stale=cart()
    action='Choose restaurant dish '+alt['dish']['id']+' for dish '+source
    assert turn(action)['kind']=='clarify' and cart()==stale
    result=turn('Change restaurant for dish '+source)
    alt=next(x for x in result['restaurant_options'] if x['dish']['restaurant_id']!=l['dish']['restaurant_id'])
    r=turn('Choose restaurant dish '+alt['dish']['id']+' for dish '+source)
    assert r['kind']=='preview',r
    after=cart();assert len(after['items'])==2
    assert any(x['dish']['id']==alt['dish']['id'] for x in after['items'])
    assert all(x in after['items'] for x in original['items'] if x['dish']['id']!=source)
    assert alt['restaurant'] in r['text']
    assert h.get('/api/orders/latest',headers=a).status_code==400
    r=turn('yes');assert r['kind']=='ordered' and r['order']['cart']['items']==after['items']
    print('PASS restaurant names, comparison, cart preservation, stale choices, explicit switch, fresh confirmation.')
