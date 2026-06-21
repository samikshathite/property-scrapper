from __future__ import annotations
import asyncio
import logging
import re
from playwright.async_api import async_playwright
from .base import BaseScraper
from ..models.property import Property

logger = logging.getLogger(__name__)


class GoogleSerpScraper(BaseScraper):
    """
    Searches Google for real estate queries and extracts SPONSORED (Ad) results.
    Sponsored ads are listings paid for by developers/brokers that don't appear on portals.
    """
    source_name = "google_ad"
    SEARCH_URL = "https://www.google.com/search?q={query}&hl=en&gl=in&num=20"

    def _build_queries(self, localities: list[str]) -> list[str]:
        queries = []
        for loc in localities:
            queries.append(f"flat for sale in {loc} Thane")
            queries.append(f"apartment {loc} Thane buy")
        return queries

    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        results: list[Property] = []
        queries = self._build_queries(localities)

        async with async_playwright() as pw:
            browser, context = await self._new_browser(pw)
            page = await context.new_page()
            try:
                for query in queries:
                    encoded = query.replace(" ", "+")
                    url = self.SEARCH_URL.format(query=encoded)
                    logger.info(f"[google_ad] Searching: {query}")
                    ok = await self._safe_goto(page, url)
                    if not ok:
                        continue

                    # Accept cookies if prompted
                    try:
                        btn = await page.query_selector("button[id*='accept'], #L2AGLb")
                        if btn:
                            await btn.click()
                            await asyncio.sleep(1)
                    except Exception:
                        pass

                    props = await self._extract_ads(page, query, city, localities)
                    logger.info(f"[google_ad] Found {len(props)} sponsored ads for: {query}")
                    results.extend(props)
                    await asyncio.sleep(self.delay + 2)  # extra delay for Google
            finally:
                await browser.close()
        return results

    async def _extract_ads(self, page, query: str, city: str, localities: list[str]) -> list[Property]:
        props: list[Property] = []

        # Google sponsored ads are in elements marked with "Sponsored" aria-label or data-text-ad
        # They appear in #tads (top ads) and #bottomads sections
        ad_containers = await page.query_selector_all(
            "#tads [data-text-ad], #bottomads [data-text-ad], "
            "[aria-label='Sponsored'], .uEierd"
        )

        # Fallback: look for any block with "Sponsored" text
        if not ad_containers:
            all_blocks = await page.query_selector_all("div[data-hveid]")
            for block in all_blocks:
                txt = await block.inner_text()
                if "Sponsored" in txt or "Ad ·" in txt:
                    ad_containers.append(block)

        for ad in ad_containers:
            try:
                prop = await self._parse_ad(ad, query, city, localities)
                if prop:
                    props.append(prop)
            except Exception as e:
                logger.debug(f"[google_ad] Ad parse error: {e}")
        return props

    async def _parse_ad(self, ad, query: str, city: str, localities: list[str]):
        text = (await ad.inner_text()).strip()
        if not text or len(text) < 30:
            return None

        # Skip non-real-estate ads
        keywords = ["flat", "apartment", "bhk", "sq.ft", "sqft", "possession",
                    "property", "home", "house", "floor", "builder", "thane"]
        if not any(k in text.lower() for k in keywords):
            return None

        # Get the destination URL (the actual landing page URL, not google redirect)
        link = await ad.query_selector("a[href]")
        href = await link.get_attribute("href") if link else ""
        # Google ad URLs may be google redirects; also look for displayed URL
        display_url_el = await ad.query_selector("[data-dtld], .qzEoUe, .UGIjdd")
        display_url = (await display_url_el.inner_text()).strip() if display_url_el else ""
        url = display_url if display_url.startswith("http") else href
        if not url:
            return None

        source_id = self.extract_source_id_from_url(url)
        lines = [l.strip() for l in text.splitlines() if l.strip() and l.strip() != "Sponsored"]
        title = lines[0] if lines else query[:80]

        price_lakh, area_sqft = None, None
        for line in lines:
            if price_lakh is None:
                price_lakh = self.parse_price_lakh(line)
            if area_sqft is None:
                area_sqft = self.parse_area_sqft(line)

        bhk = self.parse_bhk(text)
        prop_type = self.detect_property_type(text)

        # Try to infer locality from query or ad text
        locality = city
        for loc in localities:
            if loc.lower() in text.lower():
                locality = loc
                break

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
            description=text[:300],
        )
