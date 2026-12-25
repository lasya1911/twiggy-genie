"""Optional group ordering and personal-history features; no order placement here."""
import json, secrets, time
from collections import Counter
from datetime import datetime, timezone, timedelta
import commerce as c

def init():
    with c.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS meal_groups(code TEXT PRIMARY KEY, owner TEXT NOT NULL, city TEXT NOT NULL, budget INTEGER NOT NULL, created REAL NOT NULL, state TEXT DEFAULT 'OPEN');
        CREATE TABLE IF NOT EXISTS group_members(code TEXT,user_id TEXT,label TEXT,PRIMARY KEY(code,user_id));
        CREATE TABLE IF NOT EXISTS group_items(code TEXT,user_id TEXT,dish_id TEXT,quantity INTEGER,PRIMARY KEY(code,user_id,dish_id));
        """)

def usual(uid):
    # Only this user's non-cancelled past orders. Do not expose order addresses or other people's history.
    counts=Counter()
    with c.db() as db:
        for row in db.execute('SELECT cart FROM orders WHERE user_id=? AND cancelled=0 ORDER BY placed DESC LIMIT 50',(uid,)):
            for line in json.loads(row['cart'])['items']:
                counts[line['dish']['id']]+=line['quantity']
    return [did for did,_ in counts.most_common(20)]

def meal_period(now=None):
    hour=(now or datetime.now(timezone(timedelta(hours=5,minutes=30)))).hour
    if 5<=hour<11:return 'breakfast',('idli','dosa','poha','upma','paratha')
    if 11<=hour<16:return 'lunch',('thali','rice','biryani','dal','roti')
    if 16<=hour<19:return 'evening snack',('samosa','pakora','sandwich','chaat','vada')
    return 'dinner',('thali','biryani','rice','roti','noodles','paneer')

def group(db,code,uid,owner=False,active=False):
    g=db.execute('SELECT * FROM meal_groups WHERE code=?',(code,)).fetchone()
    if not g or not db.execute('SELECT 1 FROM group_members WHERE code=? AND user_id=?',(code,uid)).fetchone():
        raise c.DomainError('Group not found. Join using its invitation first.')
    if owner and g['owner']!=uid:raise c.DomainError('Only the host can do that.')
    if active and (g['state']!='OPEN' or time.time()-g['created']>86400):raise c.DomainError('This group is closed or expired.')
    return g

def snapshot(db,g,uid):
    rows=db.execute('SELECT i.*,m.label FROM group_items i JOIN group_members m ON i.code=m.code AND i.user_id=m.user_id WHERE i.code=? ORDER BY m.label,i.dish_id',(g['code'],)).fetchall()
    _,p=c.user(db,g['owner'])
    items=[{'dish':c.dish(c.DISHES[r['dish_id']],p).model_dump(),'quantity':r['quantity'],'member':r['label'],'mine':r['user_id']==uid,'subtotal':c.DISHES[r['dish_id']]['price']*r['quantity']} for r in rows]
    return {'code':g['code'],'city':g['city'],'budget':g['budget'],'host':uid==g['owner'],'state':'EXPIRED' if g['state']=='OPEN' and time.time()-g['created']>86400 else g['state'],'items':items,'total':sum(r['subtotal'] for r in items),'members':db.execute('SELECT count(*) FROM group_members WHERE code=?',(g['code'],)).fetchone()[0]}

def create(uid,budget):
    with c.db() as db:
        db.execute('BEGIN IMMEDIATE')
        _,p=c.user(db,uid); code=secrets.token_urlsafe(24)
        db.execute('INSERT INTO meal_groups(code,owner,city,budget,created) VALUES(?,?,?,?,?)',(code,uid,p.city,budget,time.time()))
        db.execute('INSERT INTO group_members VALUES(?,?,?)',(code,uid,'Host'))
        return snapshot(db,group(db,code,uid),uid)

def join(uid,code):
    with c.db() as db:
        db.execute('BEGIN IMMEDIATE')
        g=db.execute('SELECT * FROM meal_groups WHERE code=?',(code,)).fetchone()
        if not g or g['state']!='OPEN' or time.time()-g['created']>86400:raise c.DomainError('Group invitation is invalid or expired.')
        _,p=c.user(db,uid)
        if p.city!=g['city']:raise c.DomainError('Set your profile to the group delivery city first: '+g['city'])
        n=db.execute('SELECT count(*) FROM group_members WHERE code=?',(code,)).fetchone()[0]
        if not db.execute('SELECT 1 FROM group_members WHERE code=? AND user_id=?',(code,uid)).fetchone():
            if n>=20:raise c.DomainError('Group is full.')
            db.execute('INSERT INTO group_members VALUES(?,?,?)',(code,uid,'Guest '+str(n)))
        return snapshot(db,g,uid)

def view(uid,code):
    with c.db() as db:return snapshot(db,group(db,code,uid),uid)

def validate(db,g):
    _,host=c.user(db,g['owner'])
    if host.city!=g['city']:raise c.DomainError('Host delivery city changed; start a new group.')
    merged=Counter()
    participants=[c.user(db,r['user_id'])[1] for r in db.execute('SELECT user_id FROM group_members WHERE code=?',(g['code'],))]
    for r in db.execute('SELECT * FROM group_items WHERE code=?',(g['code'],)):
        _,p=c.user(db,r['user_id']);d=c.DISHES.get(r['dish_id'])
        c.check(d,p); c.check(d,host)
        if any(not c.compatible(d,mp) for mp in participants):raise c.DomainError('Dish conflicts with a group member dietary restriction or allergen.')
        if d['price']>p.budget or d['price']>host.budget:raise c.DomainError('Dish exceeds a member or host per-meal budget.')
        merged[r['dish_id']]+=r['quantity']
    if any(q>99 for q in merged.values()):raise c.DomainError('Maximum 99 servings per dish in the group.')
    c.enforce_cart_rules(merged,host,{'max_total':g['budget']})
    return merged

def edit(uid,code,dish_id,quantity):
    with c.db() as db:
        db.execute('BEGIN IMMEDIATE');g=group(db,code,uid,active=True)
        if quantity:
            if dish_id not in c.DISHES:raise c.DomainError('Unknown dish.')
            db.execute('INSERT INTO group_items VALUES(?,?,?,?) ON CONFLICT(code,user_id,dish_id) DO UPDATE SET quantity=excluded.quantity',(code,uid,dish_id,quantity))
            validate(db,g)
        else:
            db.execute('DELETE FROM group_items WHERE code=? AND user_id=? AND dish_id=?',(code,uid,dish_id))
        return snapshot(db,g,uid)

def transfer(uid,code):
    # Host explicitly imports a frozen group into an empty cart; no confirmation or placement.
    with c.db() as db:
        db.execute('BEGIN IMMEDIATE');g=group(db,code,uid,owner=True,active=True)
        row,p=c.user(db,uid)
        if json.loads(row['cart']):raise c.DomainError('Empty your personal cart before importing the group.')
        merged=validate(db,g)
        if not merged:raise c.DomainError('The group cart is empty.')
        # Carry every participant's exclusions forward, conservatively. Group dishes must meet the host's and all members' restrictions.
        allergens=set(); priority={'nonveg':0,'eggetarian':1,'veg':2,'jain':3}; diet=p.diet
        for member in db.execute('SELECT user_id FROM group_members WHERE code=?',(code,)):
            _,mp=c.user(db,member['user_id']);allergens.update(c.norm(x) for x in mp.allergens)
            diet=max(diet,mp.diet,key=priority.get)
        rules={'max_total':g['budget'],'allergens':sorted(allergens),'diet':diet}
        c.enforce_cart_rules(merged,p,rules)
        db.execute('UPDATE users SET cart=?,cart_rules=?,revision=revision+1 WHERE id=?',(json.dumps(dict(merged)),json.dumps(rules),uid))
        db.execute("UPDATE meal_groups SET state='IMPORTED' WHERE code=?",(code,))
        return c.makecart(*c.user(db,uid))
