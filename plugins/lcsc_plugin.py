"""
lcsc_plugin.py
==============
LCSC Electronics search plugin.
No API key required — uses public search endpoint.

Endpoint:
  GET https://wmsc.lcsc.com/ftps/wm/search/global?keyword=<part>

Covers all 11 IC categories [1].
"""

import json
import time
import os
import sys
import logging

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from plugin_base import IngestionPlugin
from models import ApiResponse, SupplierPartResult, SubstitutePartResult
from config import Config

logger = logging.getLogger(__name__)


class LCSCPlugin(IngestionPlugin):
    """
    LCSC Electronics public search plugin.
    No API key needed — highest reliability.
    """

    PLUGIN_NAME = "LCSC"
    REQUIRES_API_KEY = False
    PRIORITY = 10  # Highest priority (always available)

    SEARCH_URL = "https://wmsc.lcsc.com/ftps/wm/search/global"

    def __init__(self):
        self.session = requests.Session()
        self.session.verify = False
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.lcsc.com/",
            "Origin": "https://www.lcsc.com",
        })

    def is_available(self) -> bool:
        """LCSC is always available — no key needed."""
        return True

    def search_part(self, part_number):
        """
        GET /ftps/wm/search/global?keyword=<part>
        No API key required.
        """
        logger.info("LCSC search for: %s", part_number)
        backoff = Config.INITIAL_BACKOFF_SECONDS

        for attempt in range(1, Config.MAX_RETRIES + 1):
            start = time.time()
            try:
                resp = self.session.get(
                    self.SEARCH_URL,
                    params={"keyword": part_number},
                    timeout=Config.REQUEST_TIMEOUT_SECONDS,
                    verify=False,
                )
                elapsed = (time.time() - start) * 1000

                logger.info(
                    "LCSC HTTP %d (%.0fms) for %s",
                    resp.status_code, elapsed, part_number
                )

                if resp.status_code == 429:
                    retry = int(
                        resp.headers.get("Retry-After", backoff)
                    )
                    time.sleep(retry)
                    backoff = min(
                        backoff * Config.BACKOFF_MULTIPLIER,
                        Config.MAX_BACKOFF_SECONDS
                    )
                    continue

                if resp.status_code >= 500:
                    time.sleep(backoff)
                    backoff = min(
                        backoff * Config.BACKOFF_MULTIPLIER,
                        Config.MAX_BACKOFF_SECONDS
                    )
                    continue

                is_error = resp.status_code >= 400
                api_resp = ApiResponse(
                    api_source=self.PLUGIN_NAME,
                    endpoint_url=self.SEARCH_URL,
                    http_status_code=resp.status_code,
                    response_json=resp.text,
                    response_time_ms=elapsed,
                    is_error=is_error,
                    error_message=resp.text if is_error else None,
                )

                if not is_error:
                    api_resp.parts = self._parse_response(
                        resp.text, part_number
                    )

                return api_resp

            except requests.Timeout:
                logger.warning(
                    "LCSC timeout. Attempt %d/%d.",
                    attempt, Config.MAX_RETRIES
                )
                time.sleep(backoff)
                backoff = min(
                    backoff * Config.BACKOFF_MULTIPLIER,
                    Config.MAX_BACKOFF_SECONDS
                )

            except requests.RequestException as e:
                logger.warning(
                    "LCSC error: %s. Attempt %d/%d.",
                    str(e), attempt, Config.MAX_RETRIES
                )
                time.sleep(backoff)
                backoff = min(
                    backoff * Config.BACKOFF_MULTIPLIER,
                    Config.MAX_BACKOFF_SECONDS
                )

        return ApiResponse(
            api_source=self.PLUGIN_NAME,
            endpoint_url=self.SEARCH_URL,
            http_status_code=0,
            is_error=True,
            error_message="All retries exhausted",
        )

    def _parse_response(self, raw_json, source_part):
        """Parse LCSC search response into SupplierPartResult list."""
        parts = []
        try:
            data = json.loads(raw_json)
            if not data:
                return parts

            result = data.get("result", data.get("data", {}))
            if not result or not isinstance(result, dict):
                return parts

            # Navigate LCSC response structure
            search_vo = result.get("productSearchResultVO", {})
            product_list = []

            if isinstance(search_vo, dict):
                product_list = search_vo.get("productList", [])

            if not product_list:
                product_list = result.get(
                    "tipProductDetailUrlVO", []
                )

            if not product_list:
                product_list = result.get("productList", [])

            for pd in product_list:
                if not isinstance(pd, dict):
                    continue

                manufacturer = (
                    pd.get("brandNameEn", "") or
                    pd.get("brandName", "") or ""
                )

                mpn = (
                    pd.get("manufacturerPartNumber", "") or
                    pd.get("productModel", "") or ""
                )

                description = (
                    pd.get("productDescEn", "") or
                    pd.get("productDesc", "") or ""
                )

                datasheet = pd.get("pdfUrl", "") or ""
                if datasheet and not datasheet.startswith("http"):
                    datasheet = (
                        f"https://datasheet.lcsc.com/{datasheet}"
                    )

                lcsc_pn = pd.get("productCode", "") or ""
                product_url = pd.get("productUrl", "")
                if not product_url and lcsc_pn:
                    product_url = (
                        f"https://www.lcsc.com/product-detail/"
                        f"{lcsc_pn}.html"
                    )

                package = pd.get("encapStandard", "") or ""
                if package and description and package not in description:
                    description = f"{description} [{package}]"

                # Price
                unit_price = None
                price_list = pd.get("productPriceList", [])
                if price_list and isinstance(price_list, list):
                    for pl in price_list:
                        if isinstance(pl, dict):
                            pv = pl.get("productPrice", None)
                            if pv is not None:
                                try:
                                    unit_price = float(pv)
                                    break
                                except (ValueError, TypeError):
                                    pass

                # Stock
                qty = None
                sv = pd.get("stockNumber", pd.get("stockJs", None))
                if sv is not None:
                    try:
                        qty = int(sv)
                    except (ValueError, TypeError):
                        pass

                part = SupplierPartResult(
                    api_source=self.PLUGIN_NAME,
                    supplier_part_number=lcsc_pn,
                    manufacturer=manufacturer,
                    manufacturer_part_number=mpn,
                    description=description,
                    datasheet_url=datasheet,
                    product_url=product_url,
                    unit_price=unit_price,
                    quantity_available=qty,
                    product_category=pd.get("catalogName", ""),
                    lifecycle_status="",
                )
                parts.append(part)

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error("LCSC parse error: %s", str(e))

        return parts