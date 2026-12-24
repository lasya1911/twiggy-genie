"""Independent SDK client and adversarial integration checks."""
import asyncio, os, sys, json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from contextlib import asynccontextmanager
import commerce as c
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
@asynccontextmanager
async def connect(token):
    async with streamablehttp_client(BASE+'/mcp',headers={'Authorization':'Bearer '+token},httpx_client_factory=lambda **kw:httpx.AsyncClient(**kw,trust_env=False)) as (r,w,_):
        async with ClientSession(r,w) as s:
            await s.initialize();yield s
async def main():
    async with httpx.AsyncClient(base_url=BASE,trust_env=False) as h:
        async def token(p):return (await h.post('/api/eval/token',json=p)).json()['token']
        p={'diet':'veg','allergens':['peanut'],'city':'Bengaluru','budget':500}
        a,b=await token(p),await token(p)
        unauth=await h.post('/mcp',json={});assert unauth.status_code==401
        async with connect(a) as s,connect(b) as t:
            async def call(client,name,args={},error=False):
                res=await client.call_tool(name,args);assert bool(res.isError)==error,(name,res);return res.structuredContent
            tools=(await s.list_tools()).tools
            assert {x.name for x in tools}=={'search_restaurants','get_menu','add_to_cart','view_cart','preview_order','place_order','track_order','cancel_order'}
            assert all(x.inputSchema and x.outputSchema for x in tools)
            results=await call(s,'search_restaurants')
            assert 'description' not in json.dumps(results)
            ds=[d for r in results['restaurants'] for d in r['dishes']]
            safe=ds[0]['id']; unsafe=next(d['id'] for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and not c.compatible(d,c.Profile(**p)))
            closed=next(d['id'] for d in c.DISHES.values() if c.RESTAURANTS[d['restaurant_id']]['city']=='Bengaluru' and not c.RESTAURANTS[d['restaurant_id']]['is_open'])
            await call(s,'add_to_cart',{'dish_id':unsafe},True);await call(s,'add_to_cart',{'dish_id':closed},True)
            await call(s,'place_order',{'confirmation_id':'invented'},True)
            await call(s,'add_to_cart',{'dish_id':safe})
            pr=await call(s,'preview_order')
            await call(t,'place_order',{'confirmation_id':pr['confirmation_id']},True)
            assert not (await call(t,'view_cart'))['items']
            await call(s,'add_to_cart',{'dish_id':safe,'quantity':2,'action':'set'})
            await call(s,'place_order',{'confirmation_id':pr['confirmation_id']},True)
            pr=await call(s,'preview_order')
            with c.db() as db:db.execute('UPDATE confirmations SET expires=0 WHERE id=?',(pr['confirmation_id'],))
            await call(s,'place_order',{'confirmation_id':pr['confirmation_id']},True)
            await call(s,'add_to_cart',{'dish_id':safe,'quantity':99,'action':'set'})
            pr=await call(s,'preview_order');assert pr['requires_extra_confirmation']
            await call(s,'place_order',{'confirmation_id':pr['confirmation_id']},True)
            order=await call(s,'place_order',{'confirmation_id':pr['confirmation_id'],'high_value_confirmed':True})
            await call(s,'place_order',{'confirmation_id':pr['confirmation_id'],'high_value_confirmed':True},True)
            await call(t,'track_order',{'order_id':order['order_id']},True)
            await call(t,'cancel_order',{'order_id':order['order_id']},True)
            assert (await call(s,'cancel_order',{'order_id':order['order_id']}))['status']=='CANCELLED'
        print('PASS: actual SDK Streamable HTTP client; 8 typed tools; auth, safety, ownership, stale/expired/replay IDs, high-value approval, cancel.')
if __name__=='__main__':asyncio.run(main())
