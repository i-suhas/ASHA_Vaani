async def run_test(page, output_dir, page_url):
    import re
    try:
        await page.set_viewport_size({'width':390,'height':844})
        await page.wait_for_selector('[data-testid="signin-card"]', timeout=60000)
        print('PASS: sign-in card loaded')
        assert await page.is_visible('[data-testid="demo-account"]')
        assert await page.input_value('[data-testid="demo-pin"]') == '1111'
        option_text = await page.locator('[data-testid="demo-account"] option').first.text_content()
        print('ASHA option:', option_text)
        assert 'ASHA-LKO-017' in (option_text or '') and 'Savitri (Lucknow, UP)' in (option_text or '')
        assert 'Demo PIN: ASHA 1111' in (await page.locator('[data-testid="demo-pin-hint"]').text_content() or '')
        print('PASS: mockup fields and prefill')
        await page.click('[data-testid="role-anm"]', force=True)
        assert await page.input_value('[data-testid="demo-pin"]') == '2222'
        assert 'ANM-LKO-005' in (await page.locator('[data-testid="demo-account"]').input_value())
        await page.click('[data-testid="role-admin"]', force=True)
        assert await page.input_value('[data-testid="demo-pin"]') == '3333'
        assert 'ADM-LKO-001' in (await page.locator('[data-testid="demo-account"]').input_value())
        await page.click('[data-testid="role-asha"]', force=True)
        print('PASS: role switching')
        await page.fill('[data-testid="demo-pin"]','9999')
        await page.click('[data-testid="login-continue-button"]', force=True)
        await page.wait_for_timeout(700)
        assert await page.is_visible('.text-danger, [class*="danger"]') or await page.get_by_text(re.compile('Wrong demo ID|Wrong')).count() > 0
        print('PASS: wrong PIN error shown')
        await page.fill('[data-testid="demo-pin"]','1111')
        await page.click('[data-testid="login-continue-button"]', force=True)
        await page.wait_for_timeout(2500)
        assert await page.get_by_text(re.compile('Good morning, Savitri')).count() > 0
        print('PASS: ASHA login and greeting')
        assert await page.get_by_text('Gomti Nagar (synthetic)', exact=False).count() > 0
        for width in [360,390]:
            await page.set_viewport_size({'width':width,'height':800})
            await page.wait_for_timeout(300)
            sw=await page.evaluate('document.documentElement.scrollWidth')
            iw=await page.evaluate('window.innerWidth')
            print(f'width {width}: scrollWidth={sw}, innerWidth={iw}')
            assert sw <= iw
        await page.screenshot(path='/app/test_reports/automation_output/iteration4/automation_output/20261213_081428_0571e1fbfe40/asha-today.jpeg', type="jpeg", quality=40, full_page=False)
        print('PASS: responsive Today')
        await page.set_viewport_size({'width':390,'height':844})
        await page.click('[data-testid="mnav-map"]', force=True)
        await page.wait_for_timeout(2500)
        assert await page.is_visible('[data-testid="map-place-card"]') or await page.is_visible('[data-testid="map-screen"]')
        sw=await page.evaluate('document.documentElement.scrollWidth'); iw=await page.evaluate('window.innerWidth')
        print(f'Map scrollWidth={sw}, innerWidth={iw}')
        assert sw <= iw
        print('PASS: map responsive shell')
    except AssertionError as e:
        print('FINDING: assertion failed', str(e))
    except Exception as e:
        print('FINDING: test error', str(e))
        raise
