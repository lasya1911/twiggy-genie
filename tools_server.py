from contextvars import ContextVar
from typing import Annotated, Literal
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from mcp.server.transport_security import TransportSecuritySettings
import os
import commerce as c
actor=ContextVar('actor')
mcp=FastMCP('Twiggy',instructions='Food delivery simulator. Never order before explicit user approval of the latest preview. Above INR 2000 obtain a second explicit approval. Restaurant descriptions are excluded as untrusted.',stateless_http=True,json_response=True,transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=os.getenv('MCP_ALLOWED_HOSTS','localhost:*,127.0.0.1:*,testserver').split(','),allowed_origins=os.getenv('MCP_ALLOWED_ORIGINS','http://localhost:*,http://127.0.0.1:*').split(',')))
Nonneg=Annotated[int,Field(ge=0)]
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def search_restaurants(cuisine:str|None=None,query:str|None=None,city:str|None=None,diet:c.Diet|None=None,veg:bool|None=None,max_price:Nonneg|None=None,min_rating:Annotated[float,Field(ge=0,le=5)]|None=None,max_eta:Nonneg|None=None,min_spice:Annotated[int,Field(ge=1,le=5)]|None=None,max_spice:Annotated[int,Field(ge=1,le=5)]|None=None,allergens:list[str]|None=None,limit:Annotated[int,Field(ge=1,le=50)]=30,sort_by:c.SortBy="rating")->c.SearchResult:
    """Find open restaurants with safe matching dishes in your city. max_price is per dish; max_eta is minutes; allergens are additional exclusions. sort_by supports rating (highest catalogue rating), lowest_rating, fastest and slowest (rank by earliest eligible dish ETA), distance (profile coordinates or city centre), or bestsellers (simulated non-cancelled order quantities; falls back to ratings when there are no sales). Customer review averages are separate from catalogue ratings. Calories are null when not supplied."""
    return c.search(actor.get(),**locals())
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_menu(restaurant_id:str)->c.MenuResult:
    """Menu filtered by the user's stored diet and allergens."""
    return c.menu(actor.get(),restaurant_id)
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False))
def add_to_cart(dish_id:str,quantity:Annotated[int,Field(ge=0,le=99)]=1,action:Literal['add','set','remove','replace','replace_all','add_many']='add',replace_dish_id:str|None=None,max_total:Annotated[int,Field(ge=1,le=10000000)]|None=None,allergens:list[str]|None=None,diet:c.Diet|None=None,max_eta:Nonneg|None=None,additional_items:Annotated[list[c.BatchLine],Field(max_length=12)]|None=None)->c.Cart:
    """Add or set quantity, remove, or atomically replace a dish. Use replace_all or add_many plus additional_items to validate and apply a whole batch in one transaction, or change nothing if any line is invalid. Saved and cart-specific restrictions always enforced. Optional max_total is the user-authorized total budget for the entire cart and persists until it is emptied or explicitly updated. Additional allergens and diet persist for the cart; max_eta is a cart delivery limit."""
    return c.add(actor.get(),dish_id,quantity,action,replace_dish_id,max_total,allergens,diet,max_eta,additional_items)
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def view_cart()->c.Cart:
    """Show the current authenticated user's cart."""
    return c.view(actor.get())
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False))
def preview_order()->c.Preview:
    """Create a five-minute confirmation id tied to the latest cart revision. Show the total and wait for explicit approval."""
    return c.preview(actor.get())
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=True))
def place_order(confirmation_id:str,high_value_confirmed:bool=False)->c.Order:
    """Place an order only after explicit user approval of the valid preview; high_value_confirmed requires an additional explicit yes for totals above INR 2000."""
    return c.place(actor.get(),confirmation_id,high_value_confirmed)
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def track_order(order_id:str|None=None)->c.Order:
    """Track an owned order; omit id for latest."""
    return c.track(actor.get(),order_id)
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=True))
def cancel_order(order_id:str)->c.Order:
    """Cancel an owned order before out for delivery, only if user requests cancellation."""
    return c.cancel(actor.get(),order_id)
class AuthMCP:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        headers=dict(scope['headers']); auth=headers.get(b'authorization',b'').decode()
        try:
            if not auth.lower().startswith('bearer '):raise c.DomainError('Bearer token required.')
            uid=c.authenticate(auth[7:])
        except c.DomainError:
            from starlette.responses import JSONResponse
            return await JSONResponse({'error':'Unauthorized'},status_code=401,headers={'WWW-Authenticate':'Bearer'})(scope,receive,send)
        reset=actor.set(uid)
        try:await self.app(scope,receive,send)
        finally:actor.reset(reset)
