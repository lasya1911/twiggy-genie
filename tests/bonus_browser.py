"""Optional Playwright browser regression; speech APIs mocked, not real acoustic testing."""
import os
from playwright.sync_api import sync_playwright
BASE=os.getenv('TEST_BASE','http://127.0.0.1:8000')
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'])
    a=browser.new_page(viewport={'width':1280,'height':920})
    errors=[];a.on('pageerror',lambda e:errors.append(str(e)))
    a.add_init_script("""window.SpeechRecognition=class {start(){this.onstart?.();this.onresult?.({results:[[{transcript:'Mujhe kuch teekha chahiye, 300 ke andar'}]]});this.onend?.()} stop(){this.onend?.()}};window.speechSynthesis.cancel=()=>{};window.speechSynthesis.speak=u=>{window.lastSpoken=u.text}""")
    a.goto(BASE)
    a.locator('#save').click()
    a.wait_for_function("document.querySelector('#profileDialog').open===false")
    a.locator('#mic').click()
    assert 'Mujhe' in a.locator('#message').input_value()
    assert a.locator('.bubble.user').count()==0
    a.locator('#voiceReply').check()
    a.locator('#send').click()
    a.wait_for_function("document.querySelector('#send').disabled===false")
    assert a.evaluate('window.lastSpoken')
    # Reset cart if voice-created preview present before host import.
    if a.locator('.qty button').count():
        a.locator('.qty button').first.click()
        a.wait_for_function("document.querySelector('#count').textContent==='0'")
    a.locator('#groupTop').click();a.locator('#createGroup').click()
    a.wait_for_function("document.querySelector('#groupActive').hidden===false")
    # Read the actual invitation from the rendered copy button through clipboard stub.
    a.evaluate("navigator.clipboard.writeText=async v=>{window.copiedLink=v}")
    a.locator('#copyGroup').click();link=a.evaluate('window.copiedLink')
    b=browser.new_page(viewport={'width':390,'height':844});b.on('pageerror',lambda e:errors.append(str(e)))
    b.goto(link);b.locator('#save').click()
    b.wait_for_function("document.querySelector('#groupActive').hidden===false")
    b.wait_for_function("document.querySelector('#groupDish').options.length>0")
    assert b.locator('#groupImport').is_hidden()
    b.locator('#groupAdd').click()
    b.wait_for_function("document.querySelector('#groupItems').textContent.includes('Guest 1')")
    a.locator('#refreshGroup').click()
    a.wait_for_function("document.querySelector('#groupItems').textContent.includes('Guest 1')")
    a.locator('#groupImport').click()
    a.wait_for_function("document.querySelector('#groupDialog').open===false")
    a.wait_for_function("document.querySelector('#quick').textContent.includes('Yes, place order')")
    assert not errors,errors
    print('PASS: browser invite link, separate guest profile, shared cart import with confirmation, voice transcript review and opt-in reply wiring (mock speech).')
    browser.close()
