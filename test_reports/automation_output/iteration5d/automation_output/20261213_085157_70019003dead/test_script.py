async def run_test(page, output_dir, page_url):
    try:
     await page.set_viewport_size({'width':375,'height':667}); await page.wait_for_load_state('domcontentloaded',timeout=60000); await page.wait_for_timeout(1200); await page.get_by_role('button',name='आगे बढ़ें',exact=True).click(); await page.wait_for_timeout(1800)
     ids=await page.evaluate("""() => Array.from(document.querySelectorAll('[data-testid]')).map(x=>({id:x.getAttribute('data-testid'),tag:x.tagName,vis:!!(x.offsetWidth||x.offsetHeight)})).filter(x=>x.id.includes('nav')||x.id.includes('map')||x.id.includes('voice'))""")
     print('ids',ids)
     vismap=page.locator('[data-testid="nav-map"]').filter(visible=True) if False else page.locator('[data-testid="nav-map"]')
     for i in range(await vismap.count()): print('map',i,await vismap.nth(i).is_visible())
     # use bottom fixed label via text and parent button visible
     labels=page.get_by_text('Map',exact=True)
     for i in range(await labels.count()): print('label',i,await labels.nth(i).is_visible())
     for i in range(await labels.count()):
      if await labels.nth(i).is_visible(): await labels.nth(i).click(); break
     await page.wait_for_timeout(1400)
     print('map loaded',await page.locator('[data-testid="map-locate"]').count())
     print('RESULT mobile navigation inspected')
    except Exception as e: print('FINDING:',repr(e))

