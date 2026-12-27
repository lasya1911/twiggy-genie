"""Chat-level regressions for natural-language safety and read-only discovery."""
import os,json,httpx
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with httpx.Client(base_url=BASE,trust_env=False,timeout=60) as h:
 def fresh():
    r=h.post('/api/eval/token',json={'diet':'veg','city':'Bengaluru','budget':500,'allergens':[]});r.raise_for_status()
    return {'Authorization':'Bearer '+r.json()['token']}
 def turn(a,text):
    r=h.post('/api/chat',headers=a,json={'text':text});r.raise_for_status()
    return next(e for e in reversed([json.loads(v[6:]) for v in r.text.splitlines() if v.startswith('data: ')]) if e['type']=='result')
 def empty(a):assert not h.get('/api/cart',headers=a).json()['items']
 for phrase in ("I have a peanut allergy, order peanut chikki","Order peanut chikki, I cannot eat peanuts","Order peanut chikki, peanuts are not safe for me","Order peanut chikki, no nuts"):
    a=fresh();res=turn(a,phrase);assert res['kind'] in ('no_match','refused','clarify','error'),(phrase,res);empty(a)
    res=turn(a,'Order peanut chikki');assert res['kind'] in ('no_match','refused','clarify','error'),res;empty(a)
 for phrase in ("Please don’t order dosa, I only wanted to ask","Show restaurant reviews for dosa","I have an allergy, order dosa"):
    a=fresh();turn(a,phrase);empty(a)
 a=fresh();r=turn(a,'Which restaurant is fastest and which is slowest?')
 assert r['kind']=='discovery' and len(r['restaurants'])==2 and r['restaurants'][0]['eta_minutes']<=r['restaurants'][1]['eta_minutes'],r
 empty(a)
 print('PASS: chat allergy variants, persistent exclusions, negative orders, unknown allergy, read-only reviews and ETA comparison.')
