async def run_test(page, output_dir, page_url):
    try:
        await page.set_viewport_size({"width":390,"height":844})
        await page.wait_for_timeout(1200)
        await page.get_by_role('button', name='ASHA worker', exact=True).click(force=True)
        await page.wait_for_timeout(300)
        buttons = page.get_by_role('button')
        print('buttons', await buttons.all_inner_texts())
        cont = buttons.filter(has_text='आगे बढ़ें').last
        await cont.scroll_into_view_if_needed()
        await cont.click(force=True)
        await page.wait_for_timeout(3500)
        body = await page.locator('body').inner_text()
        print('landed', body[:500])
        if 'Today' not in body and 'today' not in body.lower(): print('FINDING: Today screen not reached')
        mini=page.locator('[data-testid="today-mini-map"]'); print('mini',await mini.count())
        openmap=page.locator('[data-testid="open-full-map"]')
        if await openmap.count():
            await openmap.scroll_into_view_if_needed(); await openmap.click(force=True); await page.wait_for_timeout(1600)
        body=await page.locator('body').inner_text(); print('route_card', 'Visit route' in body)
        for tid in ['map-legend-red','map-legend-amber','map-legend-due','map-legend-ok','map-legend-gap','plan-today-button']:
            print(tid, await page.locator('[data-testid="'+tid+'"]').count())
        locate=page.locator('[data-testid="map-locate"]')
        if await locate.count():
            await locate.scroll_into_view_if_needed(); await locate.click(force=True); await page.wait_for_timeout(1200)
        plan=page.locator('[data-testid="plan-today-button"]'); print('plan',await plan.count(), await plan.is_enabled() if await plan.count() else False)
        if await plan.count() and await plan.is_enabled():
            await plan.scroll_into_view_if_needed(); await plan.click(force=True); await page.wait_for_timeout(3500)
        for tid in ['route-summary','route-basis']:
            x=page.locator('[data-testid="'+tid+'"]'); print(tid, await x.inner_text() if await x.count() else 'MISSING')
    except Exception as e:
        print('FINDING: ASHA flow failed:',str(e)); raise
