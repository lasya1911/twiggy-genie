"""Actual local browser regression; use a disposable local database."""
import os
from playwright.sync_api import sync_playwright
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
assert os.getenv('ALLOW_DISPOSABLE_DB_TEST')=='1'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--single-process','--no-zygote','--disable-gpu'])
    page=browser.new_page(viewport={'width':1440,'height':900})
    page.goto(BASE+'/',wait_until='networkidle')
    page.locator('#save').click()
    page.wait_for_function("!document.getElementById('profileDialog').open")
    page.locator('#message').fill('Order masala dosa')
    page.locator('#send').click()
    page.wait_for_function("!document.getElementById('send').disabled")
    assert page.locator('#count').inner_text()=='0'
    assert 'Which restaurant would you like to order from?' in page.locator('#conversation').inner_text()
    assert page.locator('#quick button').count()>0
    assert page.locator('#quick button').first.inner_text().startswith('Recommended:')
    page.locator('#quick button').first.click()
    page.wait_for_function("!document.getElementById('send').disabled")
    assert page.locator('#count').inner_text()=='1'
    assert page.get_by_role('button',name='Yes, place order',exact=True).is_visible()
    assert 'Happy with this?' in page.locator('#conversation').inner_text()
    assert page.locator('#cartItems').get_by_text('Change restaurant',exact=True).is_visible()
    browser.close()
print('PASS: real browser restaurant buttons, empty cart before selection, fresh preview after choosing.')
