import asyncio, json, os
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Header, HTTPException, Depends, Request, Query
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import commerce as c
import agent
import extras
from tools_server import mcp,AuthMCP
@asynccontextmanager
async def lifespan(app):
    c.init()
    extras.init()
    async with mcp.session_manager.run():yield
app=FastAPI(title='Twiggy Commerce',version='1.0.0',lifespan=lifespan)
@app.exception_handler(c.DomainError)
async def domain_error(request,exc):return JSONResponse({'error':str(exc)},status_code=400)
def auth(authorization:str=Header(default='')):
    try:
        if not authorization.lower().startswith('bearer '):raise c.DomainError('Bearer token required.')
        token=authorization[7:];return c.authenticate(token),token
    except c.DomainError as e:raise HTTPException(401,str(e),headers={'WWW-Authenticate':'Bearer'})
class Credentials(BaseModel):
    email:str=Field(min_length=3,max_length=200);password:str=Field(min_length=8,max_length=128)
class Signup(Credentials):
    profile:c.Profile
@app.post('/api/eval/token')
def eval_token(profile:c.Profile):
    if os.getenv('ENABLE_EVAL_TOKEN','true').lower()!='true':raise HTTPException(404)
    return {'token':c.create_user(profile)}
@app.post('/api/signup')
def signup(body:Signup):
    if '@' not in body.email:raise HTTPException(422,'Enter a valid email.')
    return {'token':c.create_user(body.profile,body.email,body.password)}
@app.post('/api/login')
def login(body:Credentials):return {'token':c.login(body.email,body.password)}
@app.get('/api/profile',response_model=c.Profile)
def get_profile(a=Depends(auth)):return c.profile(a[0])
@app.put('/api/profile',response_model=c.Profile)
def set_profile(profile:c.Profile,a=Depends(auth)):
    agent.STATES.pop(a[0],None)
    return c.update_profile(a[0],profile)
@app.get('/api/restaurants',response_model=c.SearchResult)
def restaurants(cuisine:str|None=None,query:str|None=None,diet:c.Diet|None=None,veg:bool|None=None,max_price:int|None=None,min_rating:float|None=None,max_eta:int|None=None,sort_by:c.SortBy="rating",limit:int=Query(30,ge=1,le=50),allergens:list[str]=Query(default=[]),a=Depends(auth)):return c.search(a[0],cuisine=cuisine,query=query,diet=diet,veg=veg,max_price=max_price,min_rating=min_rating,max_eta=max_eta,sort_by=sort_by,limit=limit,allergens=allergens)
@app.get('/api/restaurants/{restaurant_id}/menu',response_model=c.MenuResult)
def menu(restaurant_id:str,a=Depends(auth)):return c.menu(a[0],restaurant_id)
class CartEdit(BaseModel):
    dish_id:str;quantity:int=Field(default=1,ge=0,le=99);action:Literal['add','set','remove','replace','replace_all','add_many']='add';replace_dish_id:str|None=None
    max_total:int|None=Field(default=None,ge=1,le=10000000);allergens:list[str]|None=None;diet:c.Diet|None=None;max_eta:int|None=Field(default=None,ge=0)
    additional_items:list[c.BatchLine]|None=Field(default=None,max_length=12)
@app.get('/api/cart',response_model=c.Cart)
def cart(a=Depends(auth)):return c.view(a[0])
@app.post('/api/cart',response_model=c.Cart)
def edit(body:CartEdit,a=Depends(auth)):return c.add(a[0],**body.model_dump())
@app.post('/api/orders/preview',response_model=c.Preview)
def preview(a=Depends(auth)):return c.preview(a[0])
class Place(BaseModel):
    confirmation_id:str;high_value_confirmed:bool=False
@app.post('/api/orders',response_model=c.Order)
def place(body:Place,a=Depends(auth)):return c.place(a[0],**body.model_dump())
@app.get('/api/orders/latest',response_model=c.Order)
def latest(a=Depends(auth)):return c.track(a[0])
@app.get('/api/orders/{order_id}',response_model=c.Order)
def track(order_id:str,a=Depends(auth)):return c.track(a[0],order_id)
@app.post('/api/orders/{order_id}/cancel',response_model=c.Order)
def cancel(order_id:str,a=Depends(auth)):return c.cancel(a[0],order_id)
@app.get('/api/orders/{order_id}/events')
async def events(order_id:str,request:Request,a=Depends(auth)):
    c.track(a[0],order_id)
    async def stream():
        last=None
        while not await request.is_disconnected():
            order=c.track(a[0],order_id)
            if order.status!=last:
                yield 'data: '+order.model_dump_json()+'\n\n';last=order.status
            if last in ('DELIVERED','CANCELLED'):break
            await asyncio.sleep(2)
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
@app.post('/api/chat/reset')
async def reset_chat(a=Depends(auth)):
    async with agent.LOCKS[a[0]]:
        agent.STATES.pop(a[0],None)
    return {'ok':True}
class Chat(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
@app.post('/api/chat')
async def chat(body:Chat,a=Depends(auth)):
    queue=asyncio.Queue()
    async def emit(event):await queue.put(event)
    async def worker():
        try:await agent.run(a[0],a[1],body.text,emit)
        except Exception:
            import logging
            logging.exception('Chat failed')
            await emit({'type':'result','kind':'error','text':'I could not complete this request. Please try again.'})
        finally:await queue.put(None)
    async def stream():
        task=asyncio.create_task(worker())
        try:
            while (event:=await queue.get()) is not None:
                if event['type']=='result':
                    # Meaningful text deltas are sent after the commerce actions have completed.
                    for word in event['text'].split(' '):
                        yield 'data: '+json.dumps({'type':'delta','text':word+' '},ensure_ascii=False)+'\n\n'
                        await asyncio.sleep(0.012)
                yield 'data: '+json.dumps(event,ensure_ascii=False)+'\n\n'
        finally:
            if not task.done():task.cancel()
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
class GroupCreate(BaseModel):
    budget:int=Field(ge=1,le=10000000)
class GroupEdit(BaseModel):
    dish_id:str
    quantity:int=Field(ge=0,le=99)
@app.post('/api/groups')
def create_group(body:GroupCreate,a=Depends(auth)):return extras.create(a[0],body.budget)
@app.post('/api/groups/{code}/join')
def join_group(code:str,a=Depends(auth)):return extras.join(a[0],code)
@app.get('/api/groups/{code}')
def view_group(code:str,a=Depends(auth)):return extras.view(a[0],code)
@app.post('/api/groups/{code}/items')
def edit_group(code:str,body:GroupEdit,a=Depends(auth)):return extras.edit(a[0],code,body.dish_id,body.quantity)
@app.post('/api/groups/{code}/import')
async def import_group(code:str,a=Depends(auth)):
    async with agent.LOCKS[a[0]]:
        cart=extras.transfer(a[0],code)
        agent.STATES.pop(a[0],None)
        return cart
class ReviewInput(BaseModel):
    order_id:str=Field(min_length=1,max_length=100)
    stars:int=Field(ge=1,le=5)
    comment:str=Field(default='',max_length=500)
@app.get('/api/restaurants/{restaurant_id}/reviews')
def restaurant_reviews(restaurant_id:str,a=Depends(auth)):return extras.reviews(a[0],restaurant_id)
@app.get('/api/reviewable-orders')
def reviewable_orders(a=Depends(auth)):return extras.reviewable_orders(a[0])
@app.post('/api/restaurants/{restaurant_id}/reviews')
def submit_review(restaurant_id:str,body:ReviewInput,a=Depends(auth)):
    return extras.submit_review(a[0],body.order_id,restaurant_id,body.stars,body.comment)
@app.get('/health')
def health():return {'status':'ok','restaurants':len(c.RESTAURANTS),'dishes':len(c.DISHES),'storage':'postgresql' if c.storage.is_postgres() else 'sqlite'}
@app.get('/')
def index():return FileResponse(c.BASE/'static/index.html')
app.mount('/static',StaticFiles(directory=c.BASE/'static'),name='static')
# Mount SDK at root after application routes so its /mcp route retains the exact contract.
app.mount('/',AuthMCP(mcp.streamable_http_app()))
