async def run_test(page, output_dir, page_url):
    import re
    try:
        await page.set_viewport_size({"width":390,"height":844})
        await page.context.grant_permissions(["geolocation"], origin="https://simple-map-auth--7k1df17j.preview.emergentagent.com")
        await page.context.set_geolocation({"latitude":12.30515,"longitude":76.65512,"accuracy":15})
        await page.wait_for_timeout(5000)
        print('loaded', await page.title())
        # inspect initial visible text
        print((await page.locator('body').inner_text())[:1200])
        phone = page.locator('input').first
        await phone.fill('9800000002')
        buttons = page.get_by_role('button')
        print('buttons', await buttons.all_inner_texts())
        send = page.get_by_role('button', name=re.compile('Send code', re.I)).first
        await send.scroll_into_view_if_needed(); await send.click(force=True)
        await page.wait_for_timeout(1000)
        print('after send', (await page.locator('body').inner_text())[:1200])
        verify = page.get_by_role('button', name=re.compile('Verify and sign in', re.I)).first
        await verify.scroll_into_view_if_needed(); await verify.click(force=True)
        await page.wait_for_timeout(5000)
        print('signed in', await page.locator('body').inner_text()[:1200])
        mnav = page.locator('[data-testid="mnav-map"]')
        await mnav.wait_for(timeout=10000); await mnav.scroll_into_view_if_needed(); await mnav.click(force=True)
        await page.wait_for_timeout(4000)
        body = await page.locator('body').inner_text()
        print('map body', body[:2500])
        assert await page.locator('[data-testid="mnav-map"]').count() == 1
        assert 'Map data © OpenStreetMap contributors · Wikimedia maps' in body
        assert '403' not in body and 'API KEY REQUIRED' not in body
        locate = page.locator('[data-testid="map-locate"]')
        await locate.scroll_into_view_if_needed(); await locate.click(force=True)
        await page.wait_for_selector('[data-testid="map-place-card"]', timeout=20000)
        await page.wait_for_timeout(2000)
        card = await page.locator('[data-testid="map-place-card"]').inner_text()
        print('place card', card)
        assert 'Mysuru' in card or 'Mysore' in card
        assert 'Karnataka' in card
        assert '±15 m' in card
        search = page.locator('[data-testid="map-search"]')
        await search.fill('Mysuru'); await search.press('Enter'); await page.wait_for_timeout(3000)
        results = page.locator('[aria-label="Search results"]')
        await results.wait_for(timeout=10000)
        print('search results', (await results.inner_text())[:1200])
        assert await results.get_by_role('button', name='Start here', exact=True).count() > 0
        start = results.get_by_role('button', name='Start here', exact=True).first
        await start.scroll_into_view_if_needed(); await start.click(force=True); await page.wait_for_timeout(1000)
        nearby = page.get_by_role('button', name='Nearby health centres', exact=True)
        await nearby.scroll_into_view_if_needed(); await nearby.click(force=True); await page.wait_for_timeout(5000)
        body2 = await page.locator('body').inner_text()
        print('facilities section', body2[-2500:])
        assert 'Nearby health facilities' in body2
        # select first two checkboxes in visit route, plan
        checks = page.locator('input[type="checkbox"]')
        n = await checks.count(); print('checkboxes', n)
        assert n >= 2
        for i in range(2):
            await checks.nth(i).scroll_into_view_if_needed(); await checks.nth(i).check(force=True)
        plan = page.get_by_role('button', name=re.compile('Plan route', re.I)).first
        await plan.scroll_into_view_if_needed(); await plan.click(force=True); await page.wait_for_timeout(5000)
        summary = page.locator('[data-testid="route-summary"]')
        await summary.wait_for(timeout=10000)
        print('route', await summary.inner_text())
        # regression today
        today = page.locator('[data-testid="mnav-today"]')
        await today.scroll_into_view_if_needed(); await today.click(force=True); await page.wait_for_timeout(2000)
        today_body = await page.locator('body').inner_text()
        print('today', today_body[:1800])
        assert await today.count() == 1
        print('PASS: mobile map/auth/search/facilities/route/today flow')
    except AssertionError as e:
        print('FINDING: assertion failed', str(e))
    except Exception as e:
        print('FINDING: flow error', str(e))
        raise
