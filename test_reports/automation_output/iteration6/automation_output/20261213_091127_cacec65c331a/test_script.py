async def run_test(page, output_dir, page_url):
    import os
    try:
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.wait_for_timeout(3000)
        print('URL', page.url)
        print('TITLE', await page.title())
        body = await page.locator('body').inner_text()
        print('BODY_START', body[:800])
        if 'Sign in' in body or 'ASHA' in body:
            print('PASS: sign-in preview loaded')
        else:
            print('FINDING: sign-in UI not present')
        await page.screenshot(path='/app/test_reports/automation_output/iteration6/automation_output/20261213_091127_cacec65c331a/preview.jpeg', type="jpeg", quality=40, full_page=False)
    except Exception as e:
        print('FINDING: preview load failed:', str(e))
        raise
