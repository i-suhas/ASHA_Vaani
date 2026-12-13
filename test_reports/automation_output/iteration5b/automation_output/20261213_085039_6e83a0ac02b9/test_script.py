async def run_test(page, output_dir, page_url):
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    try:
        await page.set_viewport_size({"width":375,"height":667})
        await page.wait_for_load_state("domcontentloaded", timeout=60000); await page.wait_for_timeout(1500)
        btn=page.get_by_role("button", name="आगे बढ़ें", exact=True)
        await btn.scroll_into_view_if_needed(); await btn.click(); await page.wait_for_timeout(3000)
        print("PASS login", (await page.locator('body').inner_text())[:300])
        await page.get_by_text("Map", exact=True).first.click(); await page.wait_for_timeout(1800)
        print("PASS map", await page.locator('[data-testid="map-locate"]').count())
        # Browser sandbox GPS may be unavailable; verify graceful UI behavior
        await page.locator('[data-testid="map-locate"]').click(); await page.wait_for_timeout(2500)
        print("place", await page.locator('[data-testid="map-place-card"]').count(), "body-tail", (await page.locator('body').inner_text())[-400:])
        print("plan", await page.locator('[data-testid="plan-today-button"]').count())
        await page.get_by_text("Speak", exact=True).first.click(); await page.wait_for_timeout(1000)
        print("speak-loaded", await page.locator('textarea').count(), (await page.locator('body').inner_text())[-500:])
        if await page.locator('textarea').count():
            await page.locator('textarea').first.fill('plan my nearby pending visits for today')
            # VoicePanel uses button with aria-label likely Send
            send=page.locator('button[aria-label*="Send"], button[title*="Send"]').first
            print("send", await send.count())
            if await send.count():
                await send.click(); await page.wait_for_timeout(3500)
                print("voice-route", await page.locator('[data-testid="open-plan-route"]').count(), (await page.locator('body').inner_text())[-800:])
        print("RESULT completed")
    except Exception as e:
        print("FINDING:",repr(e))
        try: await page.screenshot(path="/app/test_reports/automation_output/iteration5b/automation_output/20261213_085039_6e83a0ac02b9/error.jpeg", type="jpeg", quality=40, full_page=False)
        except: pass

