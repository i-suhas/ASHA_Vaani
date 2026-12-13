async def run_test(page, output_dir, page_url):
    import json
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    try:
        await page.set_viewport_size({"width": 375, "height": 667})
        await page.wait_for_load_state("domcontentloaded", timeout=60000)
        await page.wait_for_timeout(3000)
        print("STEP app-load", await page.title())
        # Login using visible demo credentials
        uid = page.locator('input').first
        print("inputs", await page.locator('input').count())
        # inspect visible text to accommodate sign-in layout
        print("body", (await page.locator('body').inner_text())[:800])
        cont = page.get_by_role("button", name="Continue", exact=True)
        await cont.scroll_into_view_if_needed()
        await cont.click()
        await page.wait_for_timeout(2500)
        print("STEP login", (await page.locator('body').inner_text())[:500])
        # Today should load
        await page.wait_for_selector('text=Today', timeout=10000)
        print("PASS today-loaded")
        # Map navigation
        map_link = page.get_by_text("Map", exact=True).first
        await map_link.scroll_into_view_if_needed(); await map_link.click()
        await page.wait_for_timeout(1800)
        print("STEP map", (await page.locator('body').inner_text())[:700])
        locate = page.locator('[data-testid="map-locate"]')
        await locate.scroll_into_view_if_needed(); await locate.click()
        await page.wait_for_timeout(2500)
        print("place-card", await page.locator('[data-testid="map-place-card"]').count())
        if await page.locator('[data-testid="map-place-card"]').count(): print("PASS geolocation-place")
        plan = page.locator('[data-testid="plan-today-button"]')
        print("plan-button", await plan.count(), await plan.first.inner_text() if await plan.count() else "missing")
        if await plan.count() and await plan.is_enabled():
            await plan.scroll_into_view_if_needed(); await plan.click(); await page.wait_for_timeout(3000)
            print("route-summary", await page.locator('[data-testid="route-summary"]').count())
            if await page.locator('[data-testid="route-summary"]').count():
                print("PASS route", await page.locator('[data-testid="route-summary"]').inner_text())
                print("basis", await page.locator('[data-testid="route-basis"]').inner_text())
        # Speak tab
        speak = page.get_by_text("Speak", exact=True).first
        await speak.scroll_into_view_if_needed(); await speak.click(); await page.wait_for_timeout(1200)
        print("STEP speak", (await page.locator('body').inner_text())[:500])
        textareas = page.locator('textarea')
        print("textareas", await textareas.count())
        if await textareas.count():
            await textareas.first.fill("plan my nearby pending visits for today")
            # find send button
            buttons = page.get_by_role("button")
            names=[]
            for i in range(min(await buttons.count(),30)):
                try: names.append(await buttons.nth(i).inner_text())
                except: pass
            print("buttons", names)
            send = page.locator('button').filter(has_text="Send").first
            if await send.count():
                await send.click(); await page.wait_for_timeout(3500)
                print("voice-plan", await page.locator('[data-testid="open-plan-route"]').count(), (await page.locator('body').inner_text())[-700:])
        print("RESULT frontend core flow completed")
    except AssertionError as e:
        print("FINDING: assertion", e)
    except Exception as e:
        print("FINDING: runtime", repr(e))
        try: await page.screenshot(path="/app/test_reports/automation_output/iteration5/automation_output/20261213_085000_3a3666dc665a/error.jpeg", type="jpeg", quality=40, full_page=False)
        except: pass

