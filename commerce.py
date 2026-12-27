"""Persistent commerce domain. All mutations are checked inside database transactions."""
import json, os, secrets, time, math, hashlib, hmac, re
from pathlib import Path
import storage
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict
BASE=Path(__file__).parent
DATA=BASE/'data'
RESTAURANTS={r['id']:r for r in json.loads((DATA/'restaurants.json').read_text())}
DISHES={d['id']:d for d in json.loads((DATA/'dishes.json').read_text())}
CITIES={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.076,72.8777),'Delhi':(28.6139,77.209),'Hyderabad':(17.385,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
SortBy=Literal["rating","distance","bestsellers","lowest_rating","fastest","slowest"]
Diet=Literal['veg','jain','eggetarian','nonveg']
class DomainError(Exception): pass
class Profile(BaseModel):
    model_config=ConfigDict(extra='forbid')
    diet:Diet='veg'
    allergens:list[str]=Field(default_factory=list,max_length=30)
    city:Literal['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune']='Bengaluru'
    budget:int=Field(default=500,ge=1,le=100000)
    address:str=Field(default='City centre (demo)',max_length=500)
    lat:float|None=Field(default=None,ge=-90,le=90)
    lng:float|None=Field(default=None,ge=-180,le=180)
class Dish(BaseModel):
    id:str; restaurant_id:str; name:str; veg_type:str; jain_friendly:bool; spice_level:int
    allergens:list[str]; price:int; prep_minutes:int; rating:float; eta_minutes:int
    restaurant_name:str|None=None
    restaurant_rating:float|None=None
    simulated_sales:int=0
    calories_kcal:int|None=None  # No nutrition/portion data supplied in the seed.
class Restaurant(BaseModel):
    id:str; name:str; city:str; cuisine:str; rating:float; is_open:bool; price_band:int
    eta_minutes:int; dishes:list[Dish]; open_hours:str
    distance_km:float=0.0
    distance_basis:Literal["profile_coordinates","city_centre"]="city_centre"
    customer_rating:float|None=None
    review_count:int=0
class SearchResult(BaseModel):
    restaurants:list[Restaurant]
class MenuResult(BaseModel):
    restaurant:Restaurant; dishes:list[Dish]
class BatchLine(BaseModel):
    model_config=ConfigDict(extra='forbid')
    dish_id:str=Field(min_length=1,max_length=100)
    quantity:int=Field(default=1,ge=1,le=99)
class Line(BaseModel):
    dish:Dish; quantity:int; subtotal:int
class Cart(BaseModel):
    items:list[Line]; total:int; eta_minutes:int; currency:str='INR'; revision:int
class Preview(BaseModel):
    cart:Cart; confirmation_id:str; expires_at:float; requires_extra_confirmation:bool; address:str
class Order(BaseModel):
    order_id:str; status:str; cart:Cart; address:str; placed_at:float; history:list[str]
def db():
    return storage.connect()
def init():
    with db() as c:
        if storage.is_postgres():
            c.execute('BEGIN IMMEDIATE')
        else:
            c.execute('PRAGMA journal_mode=WAL')
        c.executescript("""CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,token TEXT UNIQUE,profile TEXT,cart TEXT DEFAULT '{}',revision INTEGER DEFAULT 0,cart_rules TEXT DEFAULT '{}',last_login_at DOUBLE PRECISION);
        CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY,user_id TEXT,revision INTEGER,expires DOUBLE PRECISION,used INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT,cart TEXT,address TEXT,placed DOUBLE PRECISION,cancelled DOUBLE PRECISION DEFAULT 0);
        CREATE INDEX IF NOT EXISTS orders_owner ON orders(user_id);
        CREATE TABLE IF NOT EXISTS restaurant_reviews(user_id TEXT NOT NULL,order_id TEXT NOT NULL,restaurant_id TEXT NOT NULL,stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),comment TEXT NOT NULL,updated DOUBLE PRECISION NOT NULL,PRIMARY KEY(user_id,order_id,restaurant_id));
        CREATE INDEX IF NOT EXISTS reviews_restaurant ON restaurant_reviews(restaurant_id);""")
        if storage.is_postgres():
            c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS cart_rules TEXT DEFAULT '{}'")
            c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at DOUBLE PRECISION")
        else:
            columns={r['name'] for r in c.execute('PRAGMA table_info(users)')}
            if 'cart_rules' not in columns:
                c.execute("ALTER TABLE users ADD COLUMN cart_rules TEXT DEFAULT '{}'")
            if 'last_login_at' not in columns:
                c.execute("ALTER TABLE users ADD COLUMN last_login_at DOUBLE PRECISION")
def password_hash(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(p.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def create_user(p,email=None,password=None):
    token=secrets.token_urlsafe(32); uid=secrets.token_hex(16)
    try:
        with db() as c: c.execute('INSERT INTO users(id,email,password,token,profile,last_login_at) VALUES(?,?,?,?,?,?)',(uid,email.lower().strip() if email else None,password_hash(password) if password else None,hashlib.sha256(token.encode()).hexdigest(),p.model_dump_json(),time.time() if email else None))
    except storage.INTEGRITY_ERRORS: raise DomainError('Account already exists.')
    return token
def login(email,password):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        user=c.execute('SELECT * FROM users WHERE email=?',(email.lower().strip(),)).fetchone()
        if not user or not user['password'] or not hmac.compare_digest(user['password'],password_hash(password,user['password'].split(':')[0])): raise DomainError('Invalid email or password.')
        token=secrets.token_urlsafe(32)
        c.execute('UPDATE users SET token=?,last_login_at=? WHERE id=?',(hashlib.sha256(token.encode()).hexdigest(),time.time(),user['id']))
    return token
def authenticate(token):
    if not token: raise DomainError('Missing bearer token.')
    with db() as c: row=c.execute('SELECT id FROM users WHERE token=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    if not row: raise DomainError('Invalid bearer token.')
    return row['id']
def user(c,uid):
    row=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    if not row: raise DomainError('Unknown user.')
    return row,Profile.model_validate_json(row['profile'])
def profile(uid):
    with db() as c:return user(c,uid)[1]
def update_profile(uid,p):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row,_=user(c,uid)
        kept={k:v for k,v in json.loads(row['cart']).items() if compatible(DISHES[k],p) and RESTAURANTS[DISHES[k]['restaurant_id']]['city']==p.city}
        c.execute('UPDATE users SET profile=?,cart=?,cart_rules=?,revision=revision+1 WHERE id=?',(p.model_dump_json(),json.dumps(kept),row['cart_rules'] if kept else '{}',uid))
    return p
KNOWN_ALLERGENS={'peanut','tree_nut','dairy','gluten','soy','egg','shellfish'}
def norm(x):
    x=x.lower().strip().replace(' ','_').replace('-','_')
    for suffix in ('_allergy','_allergies','_free','_intolerance'):
        if x.endswith(suffix):x=x[:-len(suffix)]
    return {'peanuts':'peanut','groundnut':'peanut','groundnuts':'peanut','milk':'dairy','lactose':'dairy','casein':'dairy','whey':'dairy','eggs':'egg','egg_white':'egg','egg_yolk':'egg','tree_nuts':'tree_nut','cashew':'tree_nut','cashews':'tree_nut','almond':'tree_nut','almonds':'tree_nut','walnut':'tree_nut','walnuts':'tree_nut','pistachio':'tree_nut','pistachios':'tree_nut','hazelnut':'tree_nut','hazelnuts':'tree_nut','wheat':'gluten','prawn':'shellfish','prawns':'shellfish','shrimp':'shellfish','shrimps':'shellfish','crab':'shellfish','lobster':'shellfish','soya':'soy','soybean':'soy','soybeans':'soy'}.get(x,x)
def allergen_keys(values):
    keys=set()
    for value in values:
        # A compound entry from a profile or MCP client must not hide an allergen.
        for component in re.split(r'[,;/&]|\band\b|\bor\b',value,flags=re.I):
            key=norm(component)
            if key in ('nut','nuts','all_nuts'):keys.update(('peanut','tree_nut'))
            elif key:keys.add(key)
    return keys
def actual_allergens(d):
    a={norm(x) for x in d['allergens']}; n=d['name'].lower()
    if 'prawn' in n or 'crab' in n: a.add('shellfish')
    if 'egg' in n or d['veg_type']=='egg': a.add('egg')
    if 'peanut' in n: a.add('peanut')
    if any(x in n for x in ('paneer','butter','custard','rasmalai','makhani')): a.add('dairy')
    return a
def compatible(d,p,extra=(),diet=None):
    if p.diet=='jain' and not (d['veg_type']=='veg' and d['jain_friendly']):return False
    if p.diet=='veg' and d['veg_type']!='veg':return False
    if p.diet=='eggetarian' and d['veg_type']=='nonveg':return False
    if diet=='jain' and not (d['veg_type']=='veg' and d['jain_friendly']):return False
    if diet=='veg' and d['veg_type']!='veg':return False
    if diet=='eggetarian' and d['veg_type']=='nonveg':return False
    keys=allergen_keys([*p.allergens,*extra])
    # Unknown categories cannot be verified from the seed: fail closed.
    return keys<=KNOWN_ALLERGENS and not (actual_allergens(d)&keys)
def distance(r,p):
    a,b=CITIES[p.city]
    if p.lat is not None and p.lng is not None:a,b=p.lat,p.lng
    a,b,x,y=map(math.radians,(a,b,r['lat'],r['lng']))
    km=6371*2*math.asin(min(1,math.sqrt(math.sin((x-a)/2)**2+math.cos(a)*math.cos(x)*math.sin((y-b)/2)**2)))
    return km
def eta(d,p):
    return d['prep_minutes']+math.ceil(distance(RESTAURANTS[d['restaurant_id']],p)*1.3/25*60)+3
def simulated_sales():
    # Aggregate quantities only; no customer IDs, addresses or order details are returned.
    counts={}
    with db() as conn:
        for row in conn.execute('SELECT cart FROM orders WHERE cancelled=0'):
            for line in json.loads(row['cart'])['items']:
                did=line['dish']['id']
                counts[did]=counts.get(did,0)+line['quantity']
    return counts
def rank_dishes(ds,sort_by):
    if sort_by in ('fastest','slowest'):
        return sorted(ds,key=lambda d:(d.eta_minutes,-d.rating,d.price,d.id))
    return sorted(ds,key=lambda d:((-d.simulated_sales if sort_by=='bestsellers' else 0),-d.rating,d.price,d.eta_minutes,d.id))
def dish(d,p,sales=None):
    return Dish(**{**d,'allergens':sorted(actual_allergens(d))},eta_minutes=eta(d,p),restaurant_name=RESTAURANTS[d['restaurant_id']]['name'],restaurant_rating=RESTAURANTS[d['restaurant_id']]['rating'],simulated_sales=(sales or {}).get(d['id'],0))
def review_stats():
    with db() as conn:
        return {row['restaurant_id']:(round(float(row['avg_stars']),2),row['n']) for row in conn.execute('SELECT restaurant_id,AVG(stars) avg_stars,COUNT(*) n FROM restaurant_reviews GROUP BY restaurant_id')}
def restaurant(r,ds,p,stats=None):
    rating,count=(stats or {}).get(r['id'],(None,0))
    return Restaurant(customer_rating=rating,review_count=count,**{k:r[k] for k in ('id','name','city','cuisine','rating','is_open','price_band','open_hours')},eta_minutes=min((d.eta_minutes for d in ds),default=0),dishes=ds,distance_km=round(distance(r,p),2),distance_basis='profile_coordinates' if p.lat is not None and p.lng is not None else 'city_centre')
def search(uid,cuisine=None,query=None,city=None,diet=None,veg=None,max_price=None,min_rating=None,max_eta=None,max_spice=None,min_spice=None,allergens=None,limit=30,sort_by:SortBy="rating"):
    p=profile(uid)
    if city and city.lower()!=p.city.lower():return SearchResult(restaurants=[])
    if veg is True and diet!='jain': diet='veg'
    if max_price is None:max_price=p.budget
    rs=[]; sales=simulated_sales() if sort_by=='bestsellers' else {}; stats=review_stats()
    for r in RESTAURANTS.values():
        if not r['is_open'] or r['city']!=p.city or (cuisine and cuisine.lower() not in r['cuisine'].lower()) or (min_rating is not None and r['rating']<min_rating):continue
        ds=[]
        for d in DISHES.values():
            if d['restaurant_id']!=r['id'] or not compatible(d,p,allergens or [],diet):continue
            if query and query.lower() not in (r['name']+' '+d['name']+' '+r['cuisine']+' '+d['id']).lower():continue
            if max_price is not None and d['price']>max_price:continue
            if max_eta is not None and eta(d,p)>max_eta:continue
            if min_spice is not None and d['spice_level']<min_spice:continue
            if max_spice is not None and d['spice_level']>max_spice:continue
            ds.append(dish(d,p,sales))
        if ds:rs.append(restaurant(r,rank_dishes(ds,sort_by),p,stats))
    def sort_key(r):
        if sort_by=='distance':return (distance(RESTAURANTS[r.id],p),-r.rating,r.id)
        if sort_by=='lowest_rating':return (r.rating,r.eta_minutes,r.id)
        if sort_by=='fastest':return (r.eta_minutes,-r.rating,r.id)
        if sort_by=='slowest':return (-r.eta_minutes,-r.rating,r.id)
        if sort_by=='bestsellers':return (-max(d.simulated_sales for d in r.dishes),-r.rating,r.eta_minutes,r.id)
        return (-r.rating,r.eta_minutes,r.id)
    return SearchResult(restaurants=sorted(rs,key=sort_key)[:limit])
def menu(uid,rid):
    p=profile(uid);r=RESTAURANTS.get(rid)
    if not r or r['city']!=p.city:raise DomainError('Restaurant not available in your city.')
    sales=simulated_sales()
    ds=[dish(d,p,sales) for d in DISHES.values() if d['restaurant_id']==rid and compatible(d,p)]
    return MenuResult(restaurant=restaurant(r,ds,p,review_stats()),dishes=rank_dishes(ds,"bestsellers"))
def check(d,p):
    if not d:raise DomainError('Unknown dish.')
    r=RESTAURANTS[d['restaurant_id']]
    if r['city']!=p.city:raise DomainError('Outside delivery city.')
    if not r['is_open']:raise DomainError('Restaurant is closed.')
    if not compatible(d,p):raise DomainError('Dish conflicts with your diet or allergens.')
def makecart(row,p):
    lines=[Line(dish=dish(DISHES[k],p),quantity=q,subtotal=DISHES[k]['price']*q) for k,q in json.loads(row['cart']).items()]
    return Cart(items=lines,total=sum(l.subtotal for l in lines),eta_minutes=max((l.dish.eta_minutes for l in lines),default=0),revision=row['revision'])
def view(uid):
    with db() as c:return makecart(*user(c,uid))
def enforce_cart_rules(cart,p,rules):
    total=sum(DISHES[k]['price']*q for k,q in cart.items())
    cap=rules.get('max_total')
    if cap is not None and total>cap:
        raise DomainError(f'Cart exceeds the explicit ₹{cap:,} budget. Confirm a new budget or reduce items.')
    for did in cart:
        d=DISHES[did];check(d,p)
        if cap is None and d['price']>p.budget:
            raise DomainError('Dish exceeds the default per-meal budget. Supply an explicit total budget to override.')
        if not compatible(d,p,rules.get('allergens',[]),rules.get('diet')):
            raise DomainError('Dish conflicts with a dietary restriction or allergen declared for this cart.')
        if rules.get('max_eta') is not None and eta(d,p)>rules['max_eta']:
            raise DomainError('Dish exceeds the delivery ETA limit declared for this cart.')
def add(uid,dish_id,quantity=1,action='add',replace_dish_id=None,max_total=None,allergens=None,diet=None,max_eta=None,additional_items=None):
    if quantity<0 or quantity>99:raise DomainError('Quantity must be between 0 and 99.')
    batch=action in ('replace_all','add_many')
    if additional_items and not batch:raise DomainError('Additional items require a batch cart action.')
    if batch and (quantity<1 or not additional_items or len(additional_items)>12):raise DomainError('Provide 2 to 13 items with positive quantities for a batch.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');row,p=user(c,uid);cart=json.loads(row['cart']);rules=json.loads(row['cart_rules'] or '{}')
        if batch:
            planned={} if action=='replace_all' else dict(cart)
            entries=[BatchLine(dish_id=dish_id,quantity=quantity)]+[BatchLine.model_validate(x) for x in additional_items]
            if allergens:rules['allergens']=sorted(set(rules.get('allergens',[]))|allergen_keys(allergens))
            if diet:
                priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                rules['diet']=max(rules.get('diet','nonveg'),diet,key=priority.get)
            if max_total is not None:rules['max_total']=max_total
            if max_eta is not None:rules['max_eta']=max_eta
            for entry in entries:
                check(DISHES.get(entry.dish_id),p)
                planned[entry.dish_id]=planned.get(entry.dish_id,0)+entry.quantity
                if planned[entry.dish_id]>99:raise DomainError('Maximum 99 per dish.')
            enforce_cart_rules(planned,p,rules)
            cart=planned
        elif action=='remove' or quantity==0:cart.pop(dish_id,None)
        else:
            check(DISHES.get(dish_id),p)
            # A declared cart exclusion can only become stricter until the cart is emptied.
            if allergens:rules['allergens']=sorted(set(rules.get('allergens',[]))|allergen_keys(allergens))
            if diet:
                priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}
                old=rules.get('diet','nonveg');rules['diet']=max(old,diet,key=priority.get)
            if max_total is not None:rules['max_total']=max_total
            if max_eta is not None:rules['max_eta']=max_eta
            if action=='replace':
                if not replace_dish_id or replace_dish_id not in cart:raise DomainError('Choose an existing item to replace.')
                cart.pop(replace_dish_id)
            cart[dish_id]=cart.get(dish_id,0)+quantity if action=='add' else quantity
            if cart[dish_id]>99:raise DomainError('Maximum 99 per dish.')
            enforce_cart_rules(cart,p,rules)
        c.execute('UPDATE users SET cart=?,cart_rules=?,revision=revision+1 WHERE id=?',(json.dumps(cart),json.dumps(rules if cart else {}),uid))
        return makecart(*user(c,uid))
def validated_cart(row,p):
    cart=makecart(row,p)
    if not cart.items:raise DomainError('Cart is empty.')
    enforce_cart_rules(json.loads(row['cart']),p,json.loads(row['cart_rules'] or '{}'))
    return cart
def preview(uid):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');row,p=user(c,uid);cart=validated_cart(row,p)
        cid=secrets.token_urlsafe(24);expires=time.time()+300
        c.execute('UPDATE confirmations SET used=1 WHERE user_id=? AND used=0',(uid,))
        c.execute('INSERT INTO confirmations(id,user_id,revision,expires) VALUES(?,?,?,?)',(cid,uid,cart.revision,expires))
        return Preview(cart=cart,confirmation_id=cid,expires_at=expires,requires_extra_confirmation=cart.total>2000,address=p.address)
STAGES=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED']
def order_obj(o):
    end=o['cancelled'] if o['cancelled']>1 else time.time()
    step=min(4,max(0,int((end-o['placed'])/float(os.getenv('ORDER_STAGE_SECONDS','15')))))
    status='CANCELLED' if o['cancelled'] else STAGES[step]
    return Order(order_id=o['id'],status=status,cart=Cart.model_validate_json(o['cart']),address=o['address'],placed_at=o['placed'],history=STAGES[:step+1]+(['CANCELLED'] if o['cancelled'] else []))
def place(uid,confirmation_id,high_value_confirmed=False):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');row,p=user(c,uid)
        conf=c.execute('SELECT * FROM confirmations WHERE id=? AND user_id=?',(confirmation_id,uid)).fetchone()
        if not conf or conf['used'] or conf['expires']<=time.time() or conf['revision']!=row['revision']:raise DomainError('Invalid, expired or stale confirmation. Preview again.')
        cart=validated_cart(row,p)
        if cart.total>2000 and not high_value_confirmed:raise DomainError('Extra explicit confirmation is required above ₹2,000.')
        oid='T'+secrets.token_hex(8).upper()
        c.execute('INSERT INTO orders(id,user_id,cart,address,placed) VALUES(?,?,?,?,?)',(oid,uid,cart.model_dump_json(),p.address,time.time()))
        c.execute('UPDATE confirmations SET used=1 WHERE id=?',(confirmation_id,))
        c.execute("UPDATE users SET cart='{}',cart_rules='{}',revision=revision+1 WHERE id=?",(uid,))
        return order_obj(c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone())
def track(uid,order_id=None):
    with db() as c:
        o=c.execute('SELECT * FROM orders WHERE user_id=? AND id=?',(uid,order_id)).fetchone() if order_id else c.execute('SELECT * FROM orders WHERE user_id=? ORDER BY placed DESC LIMIT 1',(uid,)).fetchone()
        if not o:raise DomainError('Order not found.')
        return order_obj(o)
def cancel(uid,order_id):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        o=c.execute('SELECT * FROM orders WHERE user_id=? AND id=?',(uid,order_id)).fetchone()
        if not o:raise DomainError('Order not found.')
        if o['cancelled']:return order_obj(o)
        if order_obj(o).status in ('OUT_FOR_DELIVERY','DELIVERED'):raise DomainError('Order is too far along to cancel.')
        c.execute('UPDATE orders SET cancelled=? WHERE id=?',(time.time(),order_id))
        return order_obj(c.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone())
