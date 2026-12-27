"""Read-only greeting, thanks and safe approval flow."""
import os,json,httpx
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 r=h.post('/api/eval/token',json={'diet':'veg','city':'Bengaluru','budget':500,'allergens':['peanut']});r.raise_for_status()
 a={'Authorization':'Bearer '+r.json()['token']}
 def turn(text):
    r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    result=next(e for e in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if e['type']=='result')
    if result['kind']=='choose_restaurant':
        return turn( 'Select option '+result['order_options'][0]['option_id'])
    return result
 assert turn('Hello Genie')['kind']=='clarify'
 assert not h.get('/api/cart',headers=a).json()['items']
 assert turn('Something spicy under 300 in 30 minutes')['kind']=='preview'
 assert turn('Thank you')['kind']=='message'
 assert h.get('/api/orders/latest',headers=a).status_code!=200
 assert turn('yes')['kind']=='ordered'
 print('PASS: greeting/thanks are read-only, explicit approval still required.')
