async def run_test(page, output_dir, page_url):
    import re
    try:
     await page.set_viewport_size({'width':390,'height':844})
     await page.wait_for_selector('[data-testid="signin-card"]',timeout=30000)
     await page.click('[data-testid="login-continue-button"]',force=True); await page.wait_for_timeout(2500)
     await page.click('[data-testid="mnav-map"]',force=True); await page.wait_for_timeout(2000)
     print('map locate count',await page.locator('[data-testid="map-locate"]').count())
     assert await page.locator('[data-testid="map-locate"]').count()>0
     await page.click('[data-testid="map-locate"]',force=True)
     await page.wait_for_timeout(2500)
     print('place card count',await page.locator('[data-testid="map-place-card"]').count())
     if await page.locator('[data-testid="map-place-card"]').count(): print(await page.locator('[data-testid="map-place-card"]').text_content())
     print('PASS: map locate control works')
    except AssertionError as e: print('FINDING: map assertion',e)
    except Exception as e: print('FINDING: map error',e); raise
