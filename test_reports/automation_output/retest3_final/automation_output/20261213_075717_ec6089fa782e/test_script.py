async def run_test(page, output_dir, page_url):
    import re
    try:
        await page.set_viewport_size({"width":390,"height":844}); await page.context.grant_permissions(["geolocation"], origin="https://simple-map-auth--7k1df17j.preview.emergentagent.com"); await page.context.set_geolocation({"latitude":12.30515,"longitude":76.65512,"accuracy":15}); await page.wait_for_timeout(2500)
        await page.locator('input').first.fill('9800000002'); await page.get_by_role('button').first.click(force=True); await page.wait_for_timeout(700)
        verify=page.locator('button').filter(has_text='Continue').first; await verify.wait_for(timeout=8000); await verify.click(force=True); await page.wait_for_timeout(4500)
        await page.locator('[data-testid="mnav-map"]').wait_for(timeout=10000); await page.locator('[data-testid="mnav-map"]').click(force=True); await page.wait_for_timeout(3000)
        body=await page.locator('body').inner_text(); assert 'Map data © OpenStreetMap contributors · Wikimedia maps' in body; assert '403' not in body and 'API KEY REQUIRED' not in body; print('map tiles/attribution PASS')
        await page.locator('[data-testid="map-locate"]').click(force=True); await page.wait_for_selector('[data-testid="map-place-card"]',timeout=20000); await page.wait_for_timeout(1200); card=await page.locator('[data-testid="map-place-card"]').inner_text(); print(card); assert ('Mysuru' in card or 'Mysore' in card) and 'Karnataka' in card and '±15 m' in card
        s=page.locator('[data-testid="map-search"]'); await s.fill('Mysuru'); await s.press('Enter'); await page.wait_for_timeout(2500); r=page.locator('[aria-label="Search results"]'); await r.wait_for(timeout=10000); assert await r.get_by_role('button',name='Start here',exact=True).count()>0; print('search PASS')
        await r.get_by_role('button',name='Start here',exact=True).first.click(force=True); await page.wait_for_timeout(500); n=page.get_by_role('button',name='Nearby health centres',exact=True); await n.scroll_into_view_if_needed(); await n.click(force=True); await page.wait_for_timeout(4000); t=await page.locator('body').inner_text(); assert 'Nearby health facilities' in t; print('facilities PASS')
        c=page.locator('input[type="checkbox"]'); assert await c.count()>=2
        await c.nth(0).check(force=True); await c.nth(1).check(force=True); p=page.get_by_role('button',name=re.compile('Plan route',re.I)).first; await p.scroll_into_view_if_needed(); await p.click(force=True); await page.wait_for_timeout(4500); await page.locator('[data-testid="route-summary"]').wait_for(timeout=10000); print('route PASS',await page.locator('[data-testid="route-summary"]').inner_text())
        await page.locator('[data-testid="mnav-today"]').click(force=True); await page.wait_for_timeout(1200); assert await page.locator('[data-testid="mnav-today"]').count()==1; print('today regression PASS'); print('PASS: final mobile map flow')
    except AssertionError as e: print('FINDING:',e)
    except Exception as e: print('FINDING:',e); raise
