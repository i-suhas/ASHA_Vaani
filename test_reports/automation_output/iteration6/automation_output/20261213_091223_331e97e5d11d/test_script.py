async def run_test(page, output_dir, page_url):
    try:
        await page.set_viewport_size({"width":390,"height":844}); await page.wait_for_timeout(1200)
        cont=page.get_by_role('button').filter(has_text='आगे बढ़ें').last
        await cont.scroll_into_view_if_needed(); await cont.click(force=True); await page.wait_for_timeout(4000)
        body=await page.locator('body').inner_text(); print('BODY',body[:700])
        if 'Connecting' in body: print('FINDING: login remains connecting after 4 seconds')
        mini=page.locator('[data-testid="today-mini-map"]'); print('mini_count',await mini.count())
        if await mini.count():
            openmap=page.locator('[data-testid="open-full-map"]'); await openmap.scroll_into_view_if_needed(); await openmap.click(force=True); await page.wait_for_timeout(1800)
            body=await page.locator('body').inner_text(); print('MAP',body[-900:])
            for tid in ['map-legend-red','map-legend-amber','map-legend-due','map-legend-ok','map-legend-gap','plan-today-button']:
                print(tid,await page.locator('[data-testid="'+tid+'"]').count())
    except Exception as e:
        print('FINDING: ASHA login/map failed:',str(e)); raise
