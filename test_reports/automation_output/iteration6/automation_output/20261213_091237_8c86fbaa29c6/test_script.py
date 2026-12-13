async def run_test(page, output_dir, page_url):
    try:
        await page.set_viewport_size({"width":390,"height":844}); await page.wait_for_timeout(1200)
        await page.get_by_role('button').filter(has_text='आगे बढ़ें').last.click(force=True); await page.wait_for_timeout(2500)
        maps=page.get_by_text('Map',exact=True); print('map_text_count',await maps.count())
        await maps.last.scroll_into_view_if_needed(); await maps.last.click(force=True); await page.wait_for_timeout(1800)
        body=await page.locator('body').inner_text(); print('map_screen', 'Visit route' in body, body[-700:])
        print('legend_due',await page.locator('[data-testid="map-legend-due"]').count())
    except Exception as e:
        print('FINDING: bottom Map navigation failed:',str(e)); raise
