"""User must explicitly select a restaurant before cart changes and final consent."""
import os,json,httpx
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
    def fresh():
        r=h.post('/api/eval/token',json={'city':'Bengaluru','diet':'veg','allergens':['peanut'],'budget':500});r.raise_for_status()
        return {'Authorization':'Bearer '+r.json()['token']}
    def turn(a,text):
        r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
        ev=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith('data: ')]
        return next(e for e in reversed(ev) if e['type']=='result'),[e['name'] for e in ev if e['type']=='tool' and e['status']=='running']
    def cart(a):return h.get('/api/cart',headers=a).json()
    def no_order(a):assert h.get('/api/orders/latest',headers=a).status_code==400
    a=fresh();b=fresh()
    r,calls=turn(a,'Order masala dosa');assert r['kind']=='choose_restaurant',r
    options=r['order_options'];assert options and options[0]['recommended']
    assert not cart(a)['items'] and 'add_to_cart' not in calls and 'preview_order' not in calls;no_order(a)
    assert turn(a,'yes')[0]['kind']=='clarify' and not cart(a)['items'];no_order(a)
    select='Select option '+options[-1]['option_id']
    assert turn(b,select)[0]['kind']=='clarify' and not cart(b)['items']
    r,_=turn(a,select);assert r['kind']=='preview'
    assert cart(a)['items'][0]['dish']['id']==options[-1]['items'][0]['dish']['id'];no_order(a)
    r,_=turn(a,'yes');assert r['kind']=='ordered'
    a=fresh()
    r,calls=turn(a,'Order dosa and idli under ₹700');assert r['kind']=='choose_restaurant',r
    assert not cart(a)['items'] and 'add_to_cart' not in calls
    for opt in r['order_options']:
        assert len(opt['items'])==2 and opt['total']<=700
        assert all('peanut' not in x['dish']['allergens'] and x['dish']['veg_type']=='veg' for x in opt['items'])
    opt=r['order_options'][0];assert turn(a,'Select option '+opt['option_id'])[0]['kind']=='preview'
    assert len(cart(a)['items'])==2;no_order(a)
    before=cart(a);r,_=turn(a,'Order dosa');assert r['kind']=='choose_restaurant' and cart(a)==before
    code=r['order_options'][0]['option_id']
    edit=h.post('/api/cart',headers=a,json={'dish_id':before['items'][0]['dish']['id'],'quantity':1,'action':'set'});edit.raise_for_status()
    before=cart(a);assert turn(a,'Select option '+code)[0]['kind']=='clarify' and cart(a)==before
    assert turn(a,'yes')[0]['kind']=='clarify';no_order(a)
    a=fresh();r,_=turn(a,'Order dosa from Sweet Corner 85');assert r['kind']=='preview' and all(x['dish']['restaurant_id']=='R085' for x in cart(a)['items'])
    print('PASS: restaurant-first single and multi-item options; no cart changes before selection; premature yes, cross-user and stale selection blocked; chosen restaurant respected.')
