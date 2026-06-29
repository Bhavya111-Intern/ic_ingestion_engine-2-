"""
mouser_plugin.py
================
Mouser Search API plugin.

Documentation: https://www.mouser.com/api-search/

Endpoint:
  POST /api/v2/search/partnumber?apiKey=<key>
  Body: { "SearchByPartRequest": { "mouserPartNumber": "<part>" } }

Documented response fields:
  Manufacturer, ManufacturerPartNumber, DataSheetUrl,
  Category, LifecycleStatus, SuggestedReplacement,
  ProductDetailUrl, Availability, Description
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


class MouserPlugin(IngestionPlugin):
    """Mouser Search API plugin."""

    PLUGIN_NAME = "Mouser"
    REQUIRES_API_KEY = True
    PRIORITY = 15

    BASE_URL = "https://api.mouser.com/api/v2"

    def __init__(self):
        self.api_key = os.getenv("MOUSER_API_KEY", "")

    def get_config_requirements(self):
        return ["MOUSER_API_KEY"]

    def is_available(self):
        skip = ("", "your_mouser_api_key", "SKIP")
        return bool(self.api_key) and self.api_key not in skip

    def search_part(self, part_number):
        """
        POST /api/v2/search/partnumber?apiKey=<key>
        Body: { "SearchByPartRequest":
                  { "mouserPartNumber": "<part>" } }
        """
        url = (
            f"{self.BASE_URL}/search/partnumber"
            f"?apiKey={self.api_key}"
        )
        body = {
            "SearchByPartRequest": {
                "mouserPartNumber": part_number,
            }
        }

        logger.info("Mouser search for: %s", part_number)
        backoff = Config.INITIAL_BACKOFF_SECONDS

        for attempt in range(1, Config.MAX_RETRIES + 1):
            start = time.time()
            try:
                resp = requests.post(
                    url, json=body,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    timeout=Config.REQUEST_TIMEOUT_SECONDS,
                    verify=False,
                )
                elapsed = (time.time() - start) * 1000

                logger.info(
                    "Mouser HTTP %d (%.0fms) for %s",
                    resp.status_code, elapsed, part_number
                )

                if resp.status_code == 429:
                    time.sleep(backoff)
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
                    endpoint_url=url.split("?")[0],
                    http_status_code=resp.status_code,
                    response_json=resp.text,
                    response_time_ms=elapsed,
                    is_error=is_error,
                    error_message=resp.text if is_error else None,
                )

                if not is_error:
                    parts, subs = self._parse_response(
                        resp.text, part_number
                    )
                    api_resp.parts = parts
                    api_resp.substitutes = subs

                return api_resp

            except requests.RequestException as e:
                logger.warning(
                    "Mouser error: %s. Attempt %d/%d.",
                    str(e), attempt, Config.MAX_RETRIES
                )
                time.sleep(backoff)
                backoff = min(
                    backoff * Config.BACKOFF_MULTIPLIER,
                    Config.MAX_BACKOFF_SECONDS
                )

        return ApiResponse(
            api_source=self.PLUGIN_NAME,
            endpoint_url=url.split("?")[0],
            http_status_code=0,
            is_error=True,
            error_message="All retries exhausted",
        )

    def _parse_response(self, raw_json, source_part):
        """Parse documented Mouser response fields."""
        parts = []
        subs = []

        try:
            data = json.loads(raw_json)
            if not data:
                return parts, subs

            errors = data.get("Errors", [])
            for err in errors:
                if isinstance(err, dict):
                    logger.warning(
                        "Mouser API: %s",
                        err.get("Message", str(err))
                    )

            sr = data.get("SearchResults", {})
            if not isinstance(sr, dict):
                return parts, subs

            part_list = sr.get("Parts", [])
            if not part_list:
                return parts, subs

            for pd in part_list:
                if not isinstance(pd, dict):
                    continue

                # Availability
                avail = pd.get("Availability", "")
                qty = None
                if isinstance(avail, str) and avail:
                    digits = "".join(
                        c for c in avail.split()[0] if c.isdigit()
                    )
                    if digits:
                        try:
                            qty = int(digits)
                        except ValueError:
                            pass

                # Price
                price = None
                pbs = pd.get("PriceBreaks", [])
                if pbs and isinstance(pbs, list):
                    for pb in pbs:
                        if isinstance(pb, dict):
                            ps = pb.get("Price", "")
                            if isinstance(ps, str):
                                clean = "".join(
                                    c for c in ps
                                    if c.isdigit() or c == "."
                                )
                                if clean:
                                    try:
                                        price = float(clean)
                                        break
                                    except ValueError:
                                        pass

                part = SupplierPartResult(
                    api_source=self.PLUGIN_NAME,
                    supplier_part_number=pd.get(
                        "MouserPartNumber", ""
                    ),
                    manufacturer=pd.get("Manufacturer", ""),
                    manufacturer_part_number=pd.get(
                        "ManufacturerPartNumber", ""
                    ),
                    description=pd.get("Description", ""),
                    datasheet_url=pd.get("DataSheetUrl", ""),
                    product_url=pd.get("ProductDetailUrl", ""),
                    unit_price=price,
                    quantity_available=qty,
                    product_category=pd.get("Category", ""),
                    lifecycle_status=pd.get("LifecycleStatus", ""),
                )
                parts.append(part)

                # SuggestedReplacement
                suggested = pd.get("SuggestedReplacement", "")
                if (suggested and isinstance(suggested, str)
                        and suggested.strip()):
                    sub = SubstitutePartResult(
                        api_source=self.PLUGIN_NAME,
                        source_part_number=source_part,
                        substitute_part_number=suggested.strip(),
                        substitute_manufacturer=pd.get(
                            "Manufacturer", ""
                        ),
                        description=(
                            f"Suggested replacement for {source_part}"
                        ),
                    )
                    subs.append(sub)

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error("Mouser parse error: %s", str(e))

        return parts, subs