"""
csv_plugin.py
=============
CSV file import plugin — works completely offline.
No API key, no internet needed.
Reads from csv_exports/ directory.
"""

import csv
import os
import sys
import glob
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from plugin_base import IngestionPlugin
from models import ApiResponse, SupplierPartResult
from config import Config

logger = logging.getLogger(__name__)


class CSVPlugin(IngestionPlugin):
    """
    Offline CSV import plugin.
    Searches pre-downloaded CSV files for part data.
    Always available as fallback.
    """

    PLUGIN_NAME = "CSV"
    REQUIRES_API_KEY = False
    PRIORITY = 90  # Lowest priority — fallback only

    CSV_DIR = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "csv_exports"
    )

    def __init__(self):
        self._cache = {}
        self._loaded = False

    def is_available(self):
        """Available if csv_exports/ directory has CSV files."""
        if not os.path.exists(self.CSV_DIR):
            return False
        csvs = glob.glob(os.path.join(self.CSV_DIR, "*.csv"))
        return len(csvs) > 0

    def startup(self):
        """Pre-load all CSV data into memory."""
        if self._loaded:
            return

        csv_files = glob.glob(os.path.join(self.CSV_DIR, "*.csv"))
        for csv_file in csv_files:
            self._load_csv(csv_file)

        self._loaded = True
        logger.info(
            "CSV plugin: Loaded %d parts from %d files.",
            len(self._cache), len(csv_files)
        )

    def _load_csv(self, filepath):
        """Load a CSV file into the search cache."""
        encodings = ["utf-8", "utf-8-sig", "latin-1", "cp1252"]
        for enc in encodings:
            try:
                with open(filepath, "r", encoding=enc) as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        pn = (
                            row.get("Part Number", "") or
                            row.get("part_number", "") or
                            row.get("Manufacturer Part Number", "")
                        ).strip().upper()
                        if pn:
                            self._cache[pn] = row
                return
            except UnicodeDecodeError:
                continue

    def search_part(self, part_number):
        """Search loaded CSV data for part number."""
        if not self._loaded:
            self.startup()

        pn_upper = part_number.strip().upper()
        matches = []

        for cached_pn, row in self._cache.items():
            if pn_upper in cached_pn or cached_pn in pn_upper:
                mfr = (
                    row.get("Manufacturer", "") or
                    row.get("manufacturer", "")
                )
                desc = (
                    row.get("Description", "") or
                    row.get("description", "")
                )
                ds = (
                    row.get("Datasheet URL", "") or
                    row.get("datasheet_url", "")
                )
                price_str = (
                    row.get("Unit Price", "") or
                    row.get("unit_price", "")
                )
                qty_str = (
                    row.get("Quantity Available", "") or
                    row.get("quantity_available", "")
                )
                lifecycle = (
                    row.get("Lifecycle Status", "") or
                    row.get("lifecycle_status", "")
                )

                price = None
                if price_str:
                    try:
                        clean = "".join(
                            c for c in str(price_str)
                            if c.isdigit() or c == "."
                        )
                        if clean:
                            price = float(clean)
                    except ValueError:
                        pass

                qty = None
                if qty_str:
                    try:
                        qty = int(
                            "".join(
                                c for c in str(qty_str)
                                if c.isdigit()
                            )
                        )
                    except ValueError:
                        pass

                part = SupplierPartResult(
                    api_source=self.PLUGIN_NAME,
                    supplier_part_number=cached_pn,
                    manufacturer=mfr,
                    manufacturer_part_number=cached_pn,
                    description=desc,
                    datasheet_url=ds,
                    product_url="",
                    unit_price=price,
                    quantity_available=qty,
                    product_category="",
                    lifecycle_status=lifecycle,
                )
                matches.append(part)

        return ApiResponse(
            api_source=self.PLUGIN_NAME,
            endpoint_url="csv_exports/",
            http_status_code=200,
            response_json="{}",
            response_time_ms=0,
            is_error=False,
            parts=matches,
        )