"""Optional real-browser smoke test. Run only on a disposable local server.

Install Playwright and Chromium, optionally set CHROMIUM_PATH to a browser executable.
"""
import os
from playwright.sync_api import sync_playwright
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
assert os.getenv('ALLOW_DISPOSABLE_DB_TEST')=='1','Use a disposable test deployment.'
with sync_playwright() as p:
 for w,h in [(390,844),(1440,900)]:
    options={'headless':True}
    if os.getenv('CHROMIUM_PATH'):
        options['executable_path']=os.environ['CHROMIUM_PATH']
        if os.getenv('CHROMIUM_TEST_SINGLE_PROCESS')=='1':
            options['args']=['--no-sandbox','--disable-dev-shm-usage','--single-process','--no-zygote','--disable-gpu']
    browser=p.chromium.launch(**options)
    page=browser.new_page(viewport={'width':w,'height':h},device_scale_factor=1)
    page.goto(BASE+'/',wait_until='networkidle')
    page.locator('#save').click()
    page.wait_for_function("!document.getElementById('profileDialog').open")
    assert page.locator('.chef-mini').is_visible()
    assert page.locator('.chef-art').is_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if w==1440:
        page.locator('#message').fill('what is the price of masala dosa')
        page.locator('#send').click()
        page.wait_for_function("!document.getElementById('send').disabled")
        assert 'Nothing has been added' in page.locator('#conversation').inner_text()
        assert page.locator('#count').inner_text()=='0'
        page.locator('#newChat').click()
        page.locator('.chef-art').wait_for()
        page.evaluate("ui.token='invalid-test-token';localStorage.setItem('twiggy_token',ui.token)")
        page.locator('#message').fill('Masala dosa')
        page.locator('#send').click()
        page.wait_for_function("document.getElementById('profileDialog').open")
        assert 'session is no longer valid' in page.locator('#dialogHint').inner_text()
        assert page.evaluate("localStorage.getItem('twiggy_token')") is None
    browser.close()
print('PASS: desktop/mobile mascot, no horizontal overflow, read-only price inquiry, new chat, invalid token reconnection.')
