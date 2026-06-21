from __future__ import annotations
import asyncio
import logging
import re
from playwright.async_api import async_playwright
from .base import BaseScraper
from ..models.property import Property

logger = logging.getLogger(__name__)


class MetaAdsScraper(BaseScraper):
    """
    Scrapes Meta Ad Library (facebook.com/ads/library) for real estate ads in Thane.
    No login required — Ad Library is publicly accessible.
    Searches by keyword and filters for Indian real estate ads.
    """
    source_name = "meta_ad"
    AD_LIBRARY_URL = (
        "https://www.facebook.com/ads/library/"
        "?active_status=active&ad_type=all&country=IN"
        "&q={query}&search_type=keyword_unordered&media_type=all"
    )

    def _build_queries(self, localities: list[str]) -> list[str]:
        queries = []
        for loc in localities:
            queries.append(f"{loc} Thane flat")
            queries.append(f"{loc} apartment Thane")
        # Also broad queries
        queries.append("Thane property flat buy")
        queries.append("Thane apartment possession 2026")
        return queries

    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        results: list[Property] = []
        queries = self._build_queries(localities)

        async with async_playwright() as pw:
            browser, context = await self._new_browser(pw)
            page = await context.new_page()
            try:
                for query in queries:
                    encoded = query.replace(" ", "%20")
                    url = self.AD_LIBRARY_URL.format(query=encoded)
                    logger.info(f"[meta_ad] Searching: {query}")
                    ok = await self._safe_goto(page, url)
                    if not ok:
                        continue

                    # Accept cookie dialog if present
                    try:
                        cookie_btn = await page.query_selector(
                            "[data-cookiebanner='accept_button'], "
                            "button[title='Allow all cookies'], "
                            "[aria-label='Allow all cookies']"
                        )
                        if cookie_btn:
                            await cookie_btn.click()
                            await asyncio.sleep(1)
                    except Exception:
                        pass

                    # Scroll to load more ads
                    for _ in range(3):
                        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        await asyncio.sleep(2)

                    props = await self._extract_ads(page, query, city, localities)
                    logger.info(f"[meta_ad] Found {len(props)} ads for: {query}")
                    results.extend(props)
                    await asyncio.sleep(self.delay + 1)
            finally:
                await browser.close()
        return results

    async def _extract_ads(self, page, query: str, city: str, localities: list[str]) -> list[Property]:
        props: list[Property] = []

        # Ad Library renders each ad in a div with class containing "_7jyr" or similar
        # We target the ad card containers
        ad_cards = await page.query_selector_all(
            "._7jyr, [class*='_4ik4'], [class*='x1cy8zhl'] div[role='article'], "
            "[class*='AdLibraryPagedResultsUnit']"
        )

        # Fallback: any article-like divs on the page
        if not ad_cards:
            ad_cards = await page.query_selector_all("div[role='article']")

        seen_ids: set[str] = set()
        for card in ad_cards:
            try:
                prop = await self._parse_ad_card(card, query, city, localities)
                if prop and prop.source_id not in seen_ids:
                    props.append(prop)
                    seen_ids.add(prop.source_id)
            except Exception as e:
                logger.debug(f"[meta_ad] Card parse error: {e}")
        return props

    async def _parse_ad_card(self, card, query: str, city: str, localities: list[str]):
        text = (await card.inner_text()).strip()
        if not text or len(text) < 30:
            return None

        # Filter to real-estate relevant ads
        re_keywords = ["flat", "apartment", "bhk", "sqft", "sq.ft", "property",
                       "house", "villa", "thane", "possession", "builder", "developer"]
        if not any(k in text.lower() for k in re_keywords):
            return None

        # Try to extract advertiser name (usually appears at the top of the card)
        advertiser_el = await card.query_selector(
            "[class*='_5l-3'], [class*='_4ik5'], strong, b, "
            "h2, h3, [role='heading']"
        )
        advertiser = (await advertiser_el.inner_text()).strip() if advertiser_el else None

        # Extract all links
        link = await card.query_selector("a[href*='http']")
        url = await link.get_attribute("href") if link else ""
        if not url:
            # Use the ad ID from the page URL or a hash
            url = f"https://www.facebook.com/ads/library/?q={query.replace(' ', '+')}"

        # Try to get unique ad ID from aria-label or data attributes
        ad_id_el = await card.query_selector("[data-ad-id], [data-pagelet]")
        if ad_id_el:
            source_id = await ad_id_el.get_attribute("data-ad-id") or ""
        if not source_id:
            source_id = self.extract_source_id_from_url(url + text[:50])

        lines = [l.strip() for l in text.splitlines() if l.strip()]
        title = (advertiser or lines[0])[:80]

        price_lakh, area_sqft = None, None
        for line in lines:
            if price_lakh is None:
                price_lakh = self.parse_price_lakh(line)
            if area_sqft is None:
                area_sqft = self.parse_area_sqft(line)

        bhk = self.parse_bhk(text)
        prop_type = self.detect_property_type(text)

        locality = city
        for loc in localities:
            if loc.lower() in text.lower():
                locality = loc
                break

        possession = None
        m = re.search(r"(ready|possession[:\s]+\w+ ?\d{4}|\w+ \d{4})", text, re.I)
        if m:
            possession = m.group(0).strip()

        img = await card.query_selector("img[src]")
        image_url = await img.get_attribute("src") if img else None

        return Property(
            source=self.source_name,
            source_id=source_id,
            url=url,
            title=title,
            price_lakh=price_lakh,
            area_sqft=area_sqft,
            bhk=bhk,
            locality=locality,
            city=city,
            property_type=prop_type,
            possession=possession,
            developer=advertiser,
            image_url=image_url,
            description=text[:300],
        )
