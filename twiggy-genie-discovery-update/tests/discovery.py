"""Regression checks for restaurant discovery through genuine Streamable HTTP MCP."""
import asyncio, os, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
async def main():
    async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=60) as h:
        token=(await h.post('/api/eval/token',json={'diet':'veg','allergens':['gluten','peanut'],'city':'Bengaluru','budget':500,'lat':12.97,'lng':77.59})).json()['token']
        headers={'Authorization':'Bearer '+token}
        async with streamablehttp_client(BASE+'/mcp',headers=headers,httpx_client_factory=lambda **kw:httpx.AsyncClient(**kw,trust_env=False)) as (r,w,_):
            async with ClientSession(r,w) as s:
                await s.initialize()
                async def call(name,**args):
                    result=await s.call_tool(name,args)
                    assert not result.isError,result
                    return result.structuredContent
                for sort,field in [('rating','rating'),('distance','distance_km'),('bestsellers','rating')]:
                    rs=(await call('search_restaurants',sort_by=sort,max_price=500))['restaurants']
                    assert rs
                    assert all(x['distance_basis']=='profile_coordinates' and x['is_open'] for x in rs)
                    assert all(d['veg_type']=='veg' and not set(d['allergens'])&{'gluten','peanut'} and d['price']<=500 for x in rs for d in x['dishes'])
                    if sort!='bestsellers':assert [x[field] for x in rs]==sorted([x[field] for x in rs],reverse=sort=='rating')
                nearest=(await call('search_restaurants',sort_by='distance',max_price=500))['restaurants'][0]
                proxy=(await h.get('/api/restaurants',headers=headers,params={'sort_by':'distance','max_price':500})).json()['restaurants'][0]
                assert nearest['id']==proxy['id']
                assert not (await call('view_cart'))['items']
                dish=nearest['dishes'][0]
                # Read-only discovery must not add anything.
                res=await h.post('/api/chat',headers=headers,json={'text':'Which restaurant is the closest?'})
                assert '"kind": "discovery"' in res.text,res.text
                assert not (await call('view_cart'))['items']
                res=await h.post('/api/chat',headers=headers,json={'text':'Order dish '+dish['id']+' ('+dish['name']+' from '+nearest['name']+')'})
                assert '"kind": "preview"' in res.text,res.text
                cart=await call('view_cart')
                assert len(cart['items'])==1 and cart['items'][0]['dish']['id']==dish['id']
                preview=await call('preview_order')
                order=await call('place_order',confirmation_id=preview['confirmation_id'])
                menu=await call('get_menu',restaurant_id=nearest['id'])
                assert next(d for d in menu['dishes'] if d['id']==dish['id'])['simulated_sales']>=1
                await call('cancel_order',order_id=order['order_id'])
                menu=await call('get_menu',restaurant_id=nearest['id'])
                assert next(d for d in menu['dishes'] if d['id']==dish['id'])['simulated_sales']==0
        print('PASS: rating and distance ordering, profile exclusions, REST/MCP parity, read-only discovery, exact card selection/preview, simulated popularity and cancellation.')
if __name__=='__main__':asyncio.run(main())
