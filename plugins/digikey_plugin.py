"""
digikey_plugin.py
=================
DigiKey Product Information v4 API plugin.

Documentation:
  https://developer.digikey.com/products/product-information-v4/productsearch

Endpoints:
  POST /products/v4/search/keyword
    Body: { "Keywords": "<part>", "Limit": 10, "Offset": 0 }

  GET /products/v4/search/{productNumber}/substitutions

Authentication: OAuth2
  Headers:
    X-DIGIKEY-Client-Id: <client_id>
    Authorization: Bearer <token>

Documented response fields:
  Manufacturer, ManufacturerProductNumber, Description,
  DigiKeyProductNumber, ProductUrl, UnitPrice, QuantityAvailable

NOTE: Per DigiKey API agreement Section 5.1(e), data is
      displayed only and NOT stored in a local database.
      The engine respects this by marking DigiKey data as
      display_only=True.

Supports all 11 IC categories [1]:
  Power IC, Memory IC, Flash IC, Scalar IC, Audio IC,
  USB IC, Sensor IC, Protection IC, MUX/Logic IC,
  Ethernet IC, Opto IC
"""

import json
import time
import os
import logging
from typing import Optional, List

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Import from parent directory
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from plugin_base import IngestionPlugin
from models import ApiResponse, SupplierPartResult, SubstitutePartResult
from config import Config

logger = logging.getLogger(__name__)


class DigiKeyPlugin(IngestionPlugin):
    """
    DigiKey Product Search v4 API plugin.

    Display-only per API agreement — data is shown but
    NOT persisted to the local database.
    """

    PLUGIN_NAME = "DigiKey"
    REQUIRES_API_KEY = True
    PRIORITY = 20  # High priority when available
    DISPLAY_ONLY = True  # Per DigiKey API agreement

    # API endpoints (documented)
    TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
    BASE_URL = "https://api.digikey.com/products/v4"

    def __init__(self):
        self.client_id = os.getenv("DIGIKEY_CLIENT_ID", "")
        self.client_secret = os.getenv("DIGIKEY_CLIENT_SECRET", "")
        self.access_token: Optional[str] = None
        self.token_expires_at: float = 0.0

    def get_config_requirements(self) -> List[str]:
        return ["DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET"]

    def is_available(self) -> bool:
        """Check if DigiKey credentials are configured."""
        skip_values = ("", "SKIP", "your_digikey_client_id")
        if not self.client_id or self.client_id in skip_values:
            return False
        if not self.client_secret or self.client_secret in skip_values:
            return False
        return True

    def startup(self):
        """Pre-authenticate with DigiKey OAuth2."""
        if self.is_available():
            self._authenticate()

    def _authenticate(self) -> bool:
        """
        Obtain OAuth2 access token using Client Credentials grant.
        Documented auth flow:
          POST /v1/oauth2/token
          Body: grant_type=client_credentials&client_id=...&client_secret=...
        """
        if self.access_token and time.time() < self.token_expires_at:
            return True

        logger.info("DigiKey: Authenticating via OAuth2...")

        try:
            response = requests.post(
                self.TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=Config.REQUEST_TIMEOUT_SECONDS,
                verify=False,
            )

            if response.status_code == 200:
                token_data = response.json()
                self.access_token = token_data.get("access_token")
                expires_in = token_data.get("expires_in", 3600)
                self.token_expires_at = time.time() + expires_in - 60
                logger.info(
                    "DigiKey: Auth successful. Expires in %ds.",
                    expires_in
                )
                return True
            else:
                logger.error(
                    "DigiKey: Auth failed %d — %s",
                    response.status_code, response.text[:200]
                )
                return False

        except requests.RequestException as e:
            logger.error("DigiKey: Auth network error — %s", str(e))
            return False

    def _get_headers(self) -> dict:
        """
        Build documented request headers.
        Headers:
          X-DIGIKEY-Client-Id: <client_id>
          Authorization: Bearer <token>
        """
        return {
            "X-DIGIKEY-Client-Id": self.client_id,
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request_with_retry(self, method, url, json_body=None):
        """HTTP request with exponential backoff."""
        backoff = Config.INITIAL_BACKOFF_SECONDS

        for attempt in range(1, Config.MAX_RETRIES + 1):
            start = time.time()
            try:
                if method == "POST":
                    resp = requests.post(
                        url,
                        headers=self._get_headers(),
                        json=json_body,
                        timeout=Config.REQUEST_TIMEOUT_SECONDS,
                        verify=False,
                    )
                else:
                    resp = requests.get(
                        url,
                        headers=self._get_headers(),
                        timeout=Config.REQUEST_TIMEOUT_SECONDS,
                        verify=False,
                    )

                elapsed = (time.time() - start) * 1000
                logger.info(
                    "DigiKey HTTP %d (%.0fms) attempt %d/%d",
                    resp.status_code, elapsed,
                    attempt, Config.MAX_RETRIES
                )

                # Rate limit (429) — documented in DigiKey API
                if resp.status_code == 429:
                    retry_after = int(
                        resp.headers.get("Retry-After", backoff)
                    )
                    logger.warning(
                        "DigiKey rate limited. Waiting %ds.", retry_after
                    )
                    time.sleep(retry_after)
                    backoff = min(
                        backoff * Config.BACKOFF_MULTIPLIER,
                        Config.MAX_BACKOFF_SECONDS
                    )
                    continue

                # Server error — retry
                if resp.status_code >= 500:
                    time.sleep(backoff)
                    backoff = min(
                        backoff * Config.BACKOFF_MULTIPLIER,
                        Config.MAX_BACKOFF_SECONDS
                    )
                    continue

                # Auth error — re-authenticate once
                if resp.status_code in (401, 403) and attempt == 1:
                    self.access_token = None
                    if self._authenticate():
                        continue

                is_error = resp.status_code >= 400
                return ApiResponse(
                    api_source=self.PLUGIN_NAME,
                    endpoint_url=url,
                    http_status_code=resp.status_code,
                    response_json=resp.text,
                    response_time_ms=elapsed,
                    is_error=is_error,
                    error_message=resp.text if is_error else None,
                )

            except requests.Timeout:
                logger.warning(
                    "DigiKey timeout. Attempt %d/%d.",
                    attempt, Config.MAX_RETRIES
                )
                time.sleep(backoff)
                backoff = min(
                    backoff * Config.BACKOFF_MULTIPLIER,
                    Config.MAX_BACKOFF_SECONDS
                )

            except requests.RequestException as e:
                logger.warning(
                    "DigiKey error: %s. Attempt %d/%d.",
                    str(e), attempt, Config.MAX_RETRIES
                )
                time.sleep(backoff)
                backoff = min(
                    backoff * Config.BACKOFF_MULTIPLIER,
                    Config.MAX_BACKOFF_SECONDS
                )

        return ApiResponse(
            api_source=self.PLUGIN_NAME,
            endpoint_url=url,
            http_status_code=0,
            is_error=True,
            error_message="All retries exhausted",
        )

    def search_part(self, part_number: str) -> ApiResponse:
        """
        Search DigiKey Product Search v4.

        POST /products/v4/search/keyword
        Body: { "Keywords": "<part>", "Limit": 10, "Offset": 0 }

        Documented response fields:
          Manufacturer, ManufacturerProductNumber, Description,
          DigiKeyProductNumber, ProductUrl, UnitPrice,
          QuantityAvailable
        """
        if not self._authenticate():
            return ApiResponse(
                api_source=self.PLUGIN_NAME,
                endpoint_url="",
                http_status_code=0,
                is_error=True,
                error_message="Authentication failed",
            )

        url = f"{self.BASE_URL}/search/keyword"
        body = {
            "Keywords": part_number,
            "Limit": 10,
            "Offset": 0,
        }

        logger.info("DigiKey search for: %s", part_number)
        response = self._request_with_retry("POST", url, body)

        if not response.is_error and response.response_json:
            response.parts = self._parse_products(
                response.response_json
            )

        return response

    def get_substitutes(self, part_number: str) -> ApiResponse:
        """
        Get substitution parts from DigiKey.

        GET /products/v4/search/{productNumber}/substitutions

        Substitutes should be verified per general rule [1]:
        pin-to-pin compatibility, package footprint, voltage levels,
        and operating temperature range.
        """
        if not self._authenticate():
            return ApiResponse(
                api_source=self.PLUGIN_NAME,
                endpoint_url="",
                http_status_code=0,
                is_error=True,
                error_message="Authentication failed",
            )

        url = (
            f"{self.BASE_URL}/search/"
            f"{part_number}/substitutions"
        )

        logger.info("DigiKey substitutions for: %s", part_number)
        response = self._request_with_retry("GET", url)

        if not response.is_error and response.response_json:
            response.substitutes = self._parse_substitutes(
                response.response_json, part_number
            )

        return response

    def _parse_products(self, raw_json):
        """
        Parse documented DigiKey response fields:
          Manufacturer, ManufacturerProductNumber, Description,
          DigiKeyProductNumber, ProductUrl, UnitPrice,
          QuantityAvailable
        """
        parts = []
        try:
            data = json.loads(raw_json)
            products = data.get("Products", [])

            for p in products:
                mfr_obj = p.get("Manufacturer", {})
                mfr_name = (
                    mfr_obj.get("Name", "")
                    if isinstance(mfr_obj, dict)
                    else str(mfr_obj)
                )

                price = p.get("UnitPrice")
                if price is not None:
                    try:
                        price = float(price)
                    except (ValueError, TypeError):
                        price = None

                qty = p.get("QuantityAvailable")
                if qty is not None:
                    try:
                        qty = int(qty)
                    except (ValueError, TypeError):
                        qty = None

                part = SupplierPartResult(
                    api_source=self.PLUGIN_NAME,
                    supplier_part_number=p.get(
                        "DigiKeyProductNumber", ""
                    ),
                    manufacturer=mfr_name,
                    manufacturer_part_number=p.get(
                        "ManufacturerProductNumber", ""
                    ),
                    description=p.get("Description", ""),
                    datasheet_url=p.get("DatasheetUrl", ""),
                    product_url=p.get("ProductUrl", ""),
                    unit_price=price,
                    quantity_available=qty,
                    product_category="",
                    lifecycle_status="",
                )
                parts.append(part)

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error("DigiKey parse error: %s", str(e))

        return parts

    def _parse_substitutes(self, raw_json, source_part):
        """Parse DigiKey substitution response."""
        subs = []
        try:
            data = json.loads(raw_json)
            products = data.get(
                "Products",
                data.get("Substitutions", [])
            )

            for p in products:
                mfr_obj = p.get("Manufacturer", {})
                mfr_name = (
                    mfr_obj.get("Name", "")
                    if isinstance(mfr_obj, dict)
                    else str(mfr_obj)
                )

                price = p.get("UnitPrice")
                if price is not None:
                    try:
                        price = float(price)
                    except (ValueError, TypeError):
                        price = None

                qty = p.get("QuantityAvailable")
                if qty is not None:
                    try:
                        qty = int(qty)
                    except (ValueError, TypeError):
                        qty = None

                sub = SubstitutePartResult(
                    api_source=self.PLUGIN_NAME,
                    source_part_number=source_part,
                    substitute_part_number=p.get(
                        "ManufacturerProductNumber", ""
                    ),
                    substitute_manufacturer=mfr_name,
                    description=p.get("Description", ""),
                    datasheet_url=p.get("DatasheetUrl", ""),
                    product_url=p.get("ProductUrl", ""),
                    unit_price=price,
                    quantity_available=qty,
                )
                subs.append(sub)

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error("DigiKey sub parse error: %s", str(e))

        return subs