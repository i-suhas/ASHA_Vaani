async def run_test(page, output_dir, page_url):
    try:
        await page.set_viewport_size({"width":390,"height":844})
        await page.wait_for_selector('[data-testid="signin-card"]', timeout=15000)
        print('PASS: sign-in card loaded')
        await page.screenshot(path='/app/test_reports/automation_output/20261213_075259_d2b4e9a23f97/login.jpeg', type="jpeg", quality=40, full_page=False)
        demo = page.locator('[data-testid="demo-account"]')
        await demo.select_option('9800000002')
        print('PASS: ASHA demo selected')
        send = page.locator('[data-testid="login-send-button"]')
        await send.scroll_into_view_if_needed()
        await send.click()
        await page.wait_for_selector('[data-testid="login-otp-input"]', timeout=10000)
        otp = page.locator('[data-testid="login-otp-input"]')
        value = await otp.input_value()
        print('OTP value length:', len(value))
        assert len(value) == 6
        assert await page.is_visible('[data-testid="otp-autofilled"]')
        print('PASS: OTP auto-filled and hint shown')
        verify = page.locator('[data-testid="login-verify-button"]')
        await verify.scroll_into_view_if_needed(); await verify.click()
        await page.wait_for_timeout(2500)
        body = await page.locator('body').inner_text()
        assert 'Good morning' in body
        print('PASS: ASHA lands on Today')
        for label in ['Programmes','Speak','Referrals','Ask Vaani','Map']:
            assert label in body, f'missing {label}'
        print('PASS: primary navigation visible')
    except AssertionError as e:
        print(f'FINDING: {e}')
    except Exception as e:
        print(f'FINDING: {e}')
