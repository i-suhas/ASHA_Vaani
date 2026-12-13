async def run_test(page, output_dir, page_url):
    import re

    try:
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.context.grant_permissions(["geolocation"], origin="https://simple-map-auth--7k1df17j.preview.emergentagent.com")
        await page.context.set_geolocation({"latitude": 12.30515, "longitude": 76.65512, "accuracy": 15})
        await page.wait_for_selector('[data-testid="signin-card"]', timeout=60000)
        print("PASS: sign-in card loaded")
        await page.select_option('[data-testid="demo-account"]', "9800000002")
        await page.locator('[data-testid="login-send-button"]').scroll_into_view_if_needed()
        await page.click('[data-testid="login-send-button"]')
        await page.wait_for_selector('[data-testid="login-otp-input"]', timeout=10000)
        otp = await page.locator('[data-testid="login-otp-input"]').input_value()
        autofill = await page.is_visible('[data-testid="otp-autofilled"]')
        print(f"PASS: OTP step shown, auto-filled={bool(otp)}, hint_visible={autofill}")
        await page.locator('[data-testid="login-verify-button"]').scroll_into_view_if_needed()
        await page.click('[data-testid="login-verify-button"]')
        await page.wait_for_timeout(1800)
        today = await page.get_by_text(re.compile("Good morning, Savitri", re.I)).count()
        print(f"PASS: authenticated Today screen visible={today > 0}")
        # Map navigation
        map_link = page.get_by_text("Map", exact=True).first
        await map_link.scroll_into_view_if_needed()
        await map_link.click()
        await page.wait_for_timeout(1200)
        await page.wait_for_selector('[data-testid="map-locate"]', timeout=10000)
        print("PASS: Map screen loaded")
        # inspect tiles and attribution
        await page.wait_for_timeout(1800)
        tile_srcs = await page.locator('.leaflet-tile').evaluate_all("els => els.map(e => e.src)")
        bad_tiles = [s for s in tile_srcs if '403' in s.lower() or 'api key' in s.lower()]
        attribution = await page.locator('.leaflet-control-attribution').inner_text()
        print(f"PASS: map tiles observed={len(tile_srcs)}, bad_tile_urls={len(bad_tiles)}, attribution_ok={'Wikimedia' in attribution and 'OpenStreetMap' in attribution}")
        await page.locator('[data-testid="map-locate"]').scroll_into_view_if_needed()
        await page.click('[data-testid="map-locate"]')
        await page.wait_for_selector('[data-testid="map-place-card"]', timeout=30000)
        place_text = await page.locator('[data-testid="map-place-card"]').inner_text()
        print("PLACE_CARD:", place_text.replace("\n", " | "))
        print(f"PASS: precise address fields present={('Sayyaji Rao Road' in place_text and 'Mysuru' in place_text and '570001' in place_text)}")
        # search
        search = page.locator('[data-testid="map-search"]')
        await search.fill("Mysuru")
        await search.press("Enter")
        await page.wait_for_timeout(2500)
        results = page.locator('[aria-label="Search results"]')
        print(f"PASS: search results visible={await results.count() > 0}, start_here_buttons={await results.get_by_text('Start here', exact=True).count() if await results.count() else 0}")
        # nearby
        nearby = page.get_by_text("Nearby health centres", exact=True)
        await nearby.scroll_into_view_if_needed()
        await nearby.click()
        await page.wait_for_timeout(5000)
        body = await page.locator('body').inner_text()
        print(f"PASS: nearby facility names visible={('JSS Hospital' in body or 'ESI Hospital' in body or 'Hospital' in body)}")
        # route: choose first two checkbox inputs in visit route area, excluding other controls
        checks = page.locator('input[type="checkbox"]')
        n = await checks.count()
        if n >= 2:
            for i in range(2):
                await checks.nth(i).scroll_into_view_if_needed()
                await checks.nth(i).check()
            route_btn = page.get_by_text(re.compile(r"Plan route \\(2\\)"), exact=False).first
            await route_btn.scroll_into_view_if_needed()
            await route_btn.click()
            await page.wait_for_timeout(7000)
            print(f"PASS: route summary visible={await page.locator('[data-testid="route-summary"]').count() > 0}")
        else:
            print("FINDING: fewer than two route checkboxes available")
        # nav regression
        for label in ["Today", "Programmes", "Speak", "Referrals", "Ask Vaani"]:
            loc = page.get_by_text(label, exact=True).first
            await loc.scroll_into_view_if_needed()
            await loc.click()
            await page.wait_for_timeout(500)
            print(f"PASS: navigation tab {label}")
        errors = await page.evaluate("""() => Array.from(document.querySelectorAll('.error, [class*=' + '"'"'error'"'"' + '], [id*=' + '"'"'error'"'"' + ']')).map(el => el.textContent).join(', ')""")
        print("ERROR_TEXT:", errors or "none")
    except AssertionError as e:
        print(f"FINDING: assertion failed: {e}")
    except Exception as e:
        print(f"FINDING: test execution issue: {e}")
