"""Run only against a disposable database, not the competition deployment."""
import os, sys, time, secrets, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commerce as c
import extras

assert os.getenv('ALLOW_DISPOSABLE_DB_TEST') == '1', 'Use a disposable database and opt in.'
c.init()
extras.init()
email = f'persistence-{secrets.token_hex(6)}@example.test'
password = secrets.token_urlsafe(16)
p = c.Profile(city='Bengaluru', allergens=['peanut'])
token = c.create_user(p, email, password)
uid = c.authenticate(token)
with c.db() as db:
    before = db.execute('SELECT last_login_at,password,token FROM users WHERE id=?',(uid,)).fetchone()
assert before['last_login_at'] and before['password'] != password and before['token'] != token
new_token = c.login(email,password)
try:
    c.authenticate(token)
except c.DomainError:
    pass
else:
    raise AssertionError('Old login token still valid')
with c.db() as db:
    assert db.execute('SELECT last_login_at FROM users WHERE id=?',(uid,)).fetchone()['last_login_at'] > before['last_login_at']
d = c.search(uid).restaurants[0].dishes[0]
c.add(uid,d.id)
pr = c.preview(uid)
def place(_):
    try:
        return c.place(uid,pr.confirmation_id)
    except c.DomainError:
        return None
with ThreadPoolExecutor(max_workers=2) as pool:
    results = list(pool.map(place,range(2)))
assert sum(x is not None for x in results) == 1
oid = next(x.order_id for x in results if x is not None)
# A clean Python process reinitializes the schema, then reads stored user and order.
# Test credentials travel through stdin rather than command-line arguments.
import json
code = """import json,sys,commerce as c,extras
data=json.load(sys.stdin); c.init(); extras.init()
uid=c.authenticate(data['token'])
assert c.profile(uid).allergens==['peanut']
assert c.track(uid,data['order_id']).order_id==data['order_id']
assert not c.view(uid).items
"""
subprocess.run([sys.executable,'-c',code], input=json.dumps({'token':new_token,'order_id':oid}),text=True,check=True,cwd=Path(__file__).resolve().parents[1])
print('PASS: account, hashed credentials, successful-login timestamp, token rotation, concurrent confirmation exactly once and cross-process persistence.')
