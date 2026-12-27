"""Isolated weather unit and HTTP/MCP integration tests, with simulated weather.
No live weather provider, deployment secrets or hosted database are required.
"""
import asyncio, json, os, sys, subprocess, tempfile, time, socket
from datetime import datetime, timezone, timedelta
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import weather_service as w
import commerce as c

async def unit():
    stamp=datetime.now(timezone.utc).replace(second=0,microsecond=0).isoformat()
    sample={'current':{'temperature_2m':32.4,'weather_code':0,'time':stamp}}
    assert w.parse_current(sample).label=='clear'
    assert w.preferred_terms(w.parse_current(sample))[0].startswith('lighter')
    assert 'warm' in w.preferred_terms(w.Weather(25,61,stamp))[0]
    for invalid in [{'current':{'temperature_2m':'32','weather_code':0,'time':stamp}}, {'current':{'temperature_2m':32,'weather_code':123,'time':stamp}}, {'current':{'temperature_2m':32,'weather_code':0,'time':(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()}}]:
        try:w.parse_current(invalid)
        except ValueError:pass
        else:raise AssertionError('Invalid weather was accepted')
    def request(req):
        assert req.url.host=='api.open-meteo.com' and req.url.params['latitude']==str(c.CITIES['Bengaluru'][0])
        assert set(req.url.params)=={'latitude','longitude','current','timezone','temperature_unit'}
        assert 'authorization' not in req.headers
        return httpx.Response(200,json=sample)
    key_before=os.environ.pop('WEATHER_API_KEY',None)
    assert (await w.fetch('Bengaluru',httpx.MockTransport(request))).temperature==32.4
    try:
        os.environ['WEATHER_API_KEY']='fixture-test-key'
        wp={'current':{'temp_c':32.4,'condition':{'code':1000},'last_updated_epoch':int(datetime.now(timezone.utc).timestamp())}}
        def alt(req):
            assert req.url.host=='api.weatherapi.com' and req.url.params['key']=='fixture-test-key'
            assert req.url.params['q']==','.join(map(str,c.CITIES['Bengaluru']))
            assert set(req.url.params)=={'key','q','aqi'}
            return httpx.Response(200,json=wp)
        assert (await w.fetch('Bengaluru',httpx.MockTransport(alt))).label=='clear'
        def fallback(req):
            if req.url.host=='api.weatherapi.com':return httpx.Response(503)
            assert 'key' not in req.url.params
            return request(req)
        assert (await w.fetch('Bengaluru',httpx.MockTransport(fallback))).temperature==32.4
        assert w.parse_weatherapi({'current':{**wp['current'],'condition':{'code':1183}}}).label=='rain or showers'
    finally:
        os.environ.pop('WEATHER_API_KEY',None)
        if key_before is not None:os.environ['WEATHER_API_KEY']=key_before
    original=w.fetch;calls=[]
    async def fail(city):calls.append(city);raise httpx.ConnectError('fixture unavailable')
    w.fetch=fail
    try:
        assert await w.current_weather('Bengaluru') is None
        assert await w.current_weather('Bengaluru') is None
        assert calls==['Bengaluru']
    finally:w.fetch=original;w.CACHE.clear();w.LOCKS.clear()
    print('PASS provider validation, city-only request, weather classification, failure cache')


def integration():
    # Launch an isolated real FastAPI + SDK MCP server with deterministic provider fixtures.
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    fixture='''import weather_service as w, httpx
from datetime import datetime,timezone
async def fake(city):
    if city=='Chennai': raise httpx.ConnectError('weather unavailable')
    return w.Weather(32.4 if city=='Hyderabad' else 25, 0 if city=='Hyderabad' else 61, datetime.now(timezone.utc).isoformat())
w.fetch=fake
import uvicorn
uvicorn.run('app:app',host='127.0.0.1',port=PORT,log_level='error')'''.replace('PORT',str(port))
    with tempfile.TemporaryDirectory() as d:
        env={**os.environ,'TWIGGY_DB':d+'/test.sqlite3','DATABASE_URL':'','LLM_API_KEY':'','INTERNAL_MCP_URL':base+'/mcp','MCP_ALLOWED_HOSTS':'127.0.0.1:*,localhost:*','ENABLE_EVAL_TOKEN':'true'}
        with open(d+'/server.log','w') as log:
            proc=subprocess.Popen([sys.executable,'-c',fixture],cwd=ROOT,env=env,stdout=log,stderr=log)
            try:
                with httpx.Client(base_url=base,timeout=60,trust_env=False) as h:
                    for _ in range(60):
                        try:
                            if h.get('/health',timeout=1).status_code==200:break
                        except httpx.HTTPError:pass
                        time.sleep(.25)
                    else:raise AssertionError('Local server not ready')
                    def user(city,allergens=['peanut']):
                        r=h.post('/api/eval/token',json={'diet':'veg','city':city,'budget':500,'allergens':allergens});r.raise_for_status();return {'Authorization':'Bearer '+r.json()['token']}
                    def turn(auth,msg):
                        r=h.post('/api/chat',headers=auth,json={'text':msg});r.raise_for_status();ev=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith('data: ')];return next(e for e in reversed(ev) if e['type']=='result'),ev
                    def cart(auth):return h.get('/api/cart',headers=auth).json()
                    a=user('Bengaluru')
                    prompt='Recommend food based on the weather under ₹300 within 60 minutes, no peanuts'
                    r,ev=turn(a,prompt);assert r['kind']=='discovery' and 'rain or showers' in r['text'],r
                    assert r['picks'] and not cart(a)['items']
                    assert all(c.compatible(c.DISHES[m['dish']['id']],c.Profile(city='Bengaluru',diet='veg',allergens=['peanut'])) and m['dish']['price']<=300 and m['dish']['eta_minutes']<=60 for m in r['picks'])
                    assert not any(e.get('name') in ('add_to_cart','place_order','preview_order') for e in ev)
                    # Unrelated yes does not order; explicit dish choice gets preview.
                    assert turn(a,'yes')[0]['kind']=='clarify' and not cart(a)['items']
                    r,_=turn(a,prompt);did=r['picks'][0]['dish']['id']
                    p,_=turn(a,'Order dish '+did);assert p['kind']=='preview',p
                    assert p['preview']['cart']['total']<=300
                    # Weather browse of an existing cart invalidates conversational approval and does not mutate cart.
                    before=cart(a);r,_=turn(a,'Recommend food based on the weather');assert r['kind']=='discovery';assert cart(a)==before
                    assert turn(a,'yes')[0]['kind']=='clarify'
                    assert h.get('/api/orders/latest',headers=a).status_code!=200
                    b=user('Hyderabad');r,_=turn(b,'Weather picks');assert r['kind']=='discovery' and '32.4°C' in r['text'] and 'lighter' in r['text'],r
                    assert not cart(b)['items']
                    f=user('Chennai');r,_=turn(f,'Recommend food based on the weather');assert 'unavailable' in r['text'] and 'India time' in r['text'] and r['kind'] in ('discovery','no_match'),r
                    assert not cart(f)['items']
                    r,_=turn(b,'Recommend weather food without sesame');assert r['kind']=='refused',r
                    r,_=turn(b,'Weather in Delhi');assert r['kind']=='clarify' and not cart(b)['items']
                    print('PASS real HTTP/MCP: rainy/hot/fallback, explicit restrictions, read-only recommendations, selection/preview, stale approval, unknown allergen and foreign city')
            finally:proc.terminate();proc.wait(timeout=10)

if __name__=='__main__':
    asyncio.run(unit());integration()
