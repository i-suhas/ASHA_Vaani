async def run_test(page, output_dir, page_url):
    try:
     await page.set_viewport_size({"width":375,"height":667}); await page.wait_for_load_state('domcontentloaded',timeout=60000); await page.wait_for_timeout(1200)
     await page.get_by_role('button',name='आगे बढ़ें',exact=True).click(); await page.wait_for_timeout(2200)
     nav=page.locator('nav button').filter(has_text='Map').first
     print('navmap',await nav.count(),await nav.is_visible() if await nav.count() else False)
     await nav.click(); await page.wait_for_timeout(1600)
     print('map-screen', 'Visit route' in await page.locator('body').inner_text(), await page.locator('[data-testid="map-locate"]').count())
     await page.locator('[data-testid="map-locate"]').click(); await page.wait_for_timeout(2200)
     print('gps-card',await page.locator('[data-testid="map-place-card"]').count(), 'route-btn',await page.locator('[data-testid="plan-today-button"]').count())
     speak=page.locator('nav button').filter(has_text='Speak').first; await speak.click(); await page.wait_for_timeout(1200)
     print('voice',await page.locator('textarea').count(),(await page.locator('body').inner_text())[-350:])
     if await page.locator('textarea').count():
      await page.locator('textarea').first.fill('plan my nearby pending visits for today')
      # locate submit button in VoicePanel
      sub=page.locator('button[type="submit"]').first
      print('submit',await sub.count())
      if await sub.count(): await sub.click(); await page.wait_for_timeout(3500)
      print('route-answer',await page.locator('[data-testid="open-plan-route"]').count(),(await page.locator('body').inner_text())[-600:])
     print('RESULT core navigation executed')
    except Exception as e:
     print('FINDING:',repr(e))

