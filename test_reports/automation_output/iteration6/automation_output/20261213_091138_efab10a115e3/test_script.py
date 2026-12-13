async def run_test(page, output_dir, page_url):
    try:
        await page.set_viewport_size({"width":390,"height":844})
        await page.wait_for_timeout(1500)
        # inspect accessible controls for stable selectors
        print('buttons', await page.get_by_role('button').all_inner_texts())
        selects = page.locator('select')
        print('select_count', await selects.count())
        await page.get_by_role('button', name='ASHA worker', exact=True).click(force=True)
        await page.wait_for_timeout(300)
        # continue button is localized on initial page
        btns = page.get_by_role('button')
        texts = await btns.all_inner_texts()
        continue_btn = btns.filter(has_text='बढ़ें').last
        await continue_btn.scroll_into_view_if_needed()
        await continue_btn.click(force=True)
        await page.wait_for_timeout(2500)
        body = await page.locator('body').inner_text()
        print('after_login', body[:500])
        if 'Today's route map' not in body:
            print('FINDING: Today screen not reached after demo login')
        mini = page.locator('[data-testid="today-mini-map"]')
        print('mini_visible', await mini.is_visible(), 'count', await mini.count())
        openmap = page.locator('[data-testid="open-full-map"]')
        if await openmap.count():
            await openmap.scroll_into_view_if_needed(); await openmap.click(force=True); await page.wait_for_timeout(1800)
        body = await page.locator('body').inner_text()
        print('map_has_route', 'Visit route' in body, 'body_end', body[-700:])
        for tid in ['map-legend-red','map-legend-amber','map-legend-due','map-legend-ok','map-legend-gap','plan-today-button']:
            print(tid, await page.locator(f'[data-testid="{tid}"]').count())
        locate=page.locator('[data-testid="map-locate"]')
        if await locate.count():
            await locate.scroll_into_view_if_needed(); await locate.click(force=True); await page.wait_for_timeout(1200)
            print('locate_clicked')
        plan=page.locator('[data-testid="plan-today-button"]')
        print('plan_enabled', await plan.is_enabled() if await plan.count() else False)
        if await plan.count() and await plan.is_enabled():
            await plan.scroll_into_view_if_needed(); await plan.click(force=True); await page.wait_for_timeout(3500)
        for tid in ['route-summary','route-basis']:
            loc=page.locator(f'[data-testid="{tid}"]'); print(tid, await loc.inner_text() if await loc.count() else 'MISSING')
        await page.screenshot(path='/app/test_reports/automation_output/iteration6/automation_output/20261213_091138_efab10a115e3/asha-map.jpeg', type="jpeg", quality=40, full_page=False)
    except Exception as e:
        print('FINDING: ASHA map flow failed:',str(e)); raise
