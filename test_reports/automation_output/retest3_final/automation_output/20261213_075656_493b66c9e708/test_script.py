async def run_test(page, output_dir, page_url):
    import re
    try:
        await page.set_viewport_size({"width":390,"height":844})
        await page.context.grant_permissions(["geolocation"], origin="https://simple-map-auth--7k1df17j.preview.emergentagent.com")
        await page.context.set_geolocation({"latitude":12.30515,"longitude":76.65512,"accuracy":15})
        await page.wait_for_timeout(3000)
        await page.locator('input').first.fill('9800000002')
        send = page.get_by_role('button').first
        await send.scroll_into_view_if_needed(); await send.click(force=True); await page.wait_for_timeout(1000)
        print('after send', (await page.locator('body').inner_text())[:1000])
        verify = page.get_by_role('button', name=re.compile('Verify|सत्यापित|sign in', re.I)).first
        await verify.wait_for(timeout=10000); await verify.scroll_into_view_if_needed(); await verify.click(force=True)
        await page.wait_for_timeout(5000)
        await page.locator('[data-testid="mnav-map"]').wait_for(timeout=10000)
        await page.locator('[data-testid="mnav-map"]').click(force=True); await page.wait_for_timeout(3500)
        body = await page.locator('body').inner_text(); print('map', body[:1800])
        assert 'Map data © OpenStreetMap contributors · Wikimedia maps' in body
        assert '403' not in body and 'API KEY REQUIRED' not in body
        await page.locator('[data-testid="map-locate"]').click(force=True)
        await page.wait_for_selector('[data-testid="map-place-card"]', timeout=20000); await page.wait_for_timeout(1500)
        card=await page.locator('[data-testid="map-place-card"]').inner_text(); print('card',card)
        assert 'Mysuru' in card or 'Mysore' in card; assert 'Karnataka' in card; assert '±15 m' in card
        search=page.locator('[data-testid="map-search"]'); await search.fill('Mysuru'); await search.press('Enter'); await page.wait_for_timeout(2500)
        results=page.locator('[aria-label="Search results"]'); await results.wait_for(timeout=10000); print('results', (await results.inner_text())[:1000])
        start=results.get_by_role('button',name='Start here',exact=True).first; await start.scroll_into_view_if_needed(); await start.click(force=True)
        await page.wait_for_timeout(800)
        nearby=page.get_by_role('button',name='Nearby health centres',exact=True); await nearby.scroll_into_view_if_needed(); await nearby.click(force=True); await page.wait_for_timeout(5000)
        text=await page.locator('body').inner_text(); print('facilities',text[-1800:]); assert 'Nearby health facilities' in text
        checks=page.locator('input[type="checkbox"]'); assert await checks.count()>=2
        for i in range(2): await checks.nth(i).check(force=True)
        plan=page.get_by_role('button',name=re.compile('Plan route',re.I)).first; await plan.scroll_into_view_if_needed(); await plan.click(force=True); await page.wait_for_timeout(4500)
        summary=page.locator('[data-testid="route-summary"]'); await summary.wait_for(timeout=10000); print('route',await summary.inner_text())
        await page.locator('[data-testid="mnav-today"]').click(force=True); await page.wait_for_timeout(1500); print('today visible',await page.locator('[data-testid="mnav-today"]').count())
        print('PASS: full mobile retest')
    except AssertionError as e: print('FINDING: assertion failed',e)
    except Exception as e: print('FINDING: flow error',e); raise
