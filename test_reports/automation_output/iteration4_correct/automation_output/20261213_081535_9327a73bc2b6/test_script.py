async def run_test(page, output_dir, page_url):
    import re
    try:
        await page.set_viewport_size({'width':390,'height':844})
        await page.wait_for_selector('[data-testid="signin-card"]', timeout=60000)
        print('PASS: sign-in card loaded')
        assert await page.input_value('[data-testid="demo-pin"]') == '1111'
        option_text=await page.locator('[data-testid="demo-account"] option').first.text_content()
        assert 'ASHA-LKO-017' in (option_text or '') and 'Savitri (Lucknow, UP)' in (option_text or '')
        print('PASS: mockup fields')
        await page.click('[data-testid="role-anm"]',force=True); assert await page.input_value('[data-testid="demo-pin"]')=='2222'
        await page.click('[data-testid="role-admin"]',force=True); assert await page.input_value('[data-testid="demo-pin"]')=='3333'
        await page.click('[data-testid="role-asha"]',force=True)
        print('PASS: role switching')
        await page.fill('[data-testid="demo-pin"]','9999'); await page.click('[data-testid="login-continue-button"]',force=True); await page.wait_for_timeout(500)
        assert await page.get_by_text(re.compile('Wrong demo ID|Wrong'), exact=False).count()>0
        print('PASS: wrong PIN error')
        await page.fill('[data-testid="demo-pin"]','1111'); await page.click('[data-testid="login-continue-button"]',force=True); await page.wait_for_timeout(3000)
        assert await page.get_by_text(re.compile('Good morning, Savitri')).count()>0
        assert await page.get_by_text('Gomti Nagar (synthetic)',exact=False).count()>0
        print('PASS: ASHA login and greeting')
        for width in [360,390]:
          await page.set_viewport_size({'width':width,'height':800}); await page.wait_for_timeout(250)
          sw=await page.evaluate('document.documentElement.scrollWidth'); iw=await page.evaluate('window.innerWidth'); print(width,sw,iw); assert sw<=iw
        print('PASS: Today responsive')
        await page.set_viewport_size({'width':390,'height':844}); await page.click('[data-testid="mnav-map"]',force=True); await page.wait_for_timeout(2500)
        assert await page.is_visible('[data-testid="map-screen"]') or await page.is_visible('[data-testid="map-place-card"]')
        sw=await page.evaluate('document.documentElement.scrollWidth'); iw=await page.evaluate('window.innerWidth'); assert sw<=iw
        print('PASS: map responsive')
    except AssertionError as e:
        print('FINDING: assertion failed',e)
    except Exception as e:
        print('FINDING: test error',e); raise
