"""
ingestion_engine.py
===================
Core ingestion engine with plugin architecture.

THIS FILE NEVER NEEDS TO CHANGE when adding new API sources.
Just drop a new plugin into the plugins/ directory.

Covers all 11 IC categories [1]:
  Power IC, Memory IC, Flash IC, Scalar IC, Audio IC,
  USB IC, Sensor IC, Protection IC, MUX/Logic IC,
  Ethernet IC, Opto IC
"""

import time
import logging
from typing import List, Optional

from config import Config
from database import DatabaseManager
from plugin_base import IngestionPlugin
from plugin_registry import discover_plugins, get_available_plugins
from models import ApiResponse

logger = logging.getLogger(__name__)


class IngestionEngine:
    """
    API-agnostic IC ingestion engine.

    Discovers all available plugins automatically.
    Queries each plugin and aggregates results.
    Stores data in SQLite with proper attribution.

    To add a new API source:
      1. Create a file in plugins/ inheriting IngestionPlugin
      2. Restart — the engine discovers it automatically
      3. No changes needed to this file

    For each IC category [1], the engine collects:
      - Power IC: Vin/Vout, current, efficiency [1]
      - Memory IC: density, interface, endurance [1]
      - Flash IC: density, SPI mode, speed [1]
      - Scalar IC: resolution, interfaces [1]
      - Audio IC: channels, SNR, THD+N [1]
      - USB IC: standard, ports, data rate [1]
      - Sensor IC: type, range, accuracy [1]
      - Protection IC: clamping voltage, ESD rating [1]
      - MUX/Logic IC: channels, Ron, bandwidth [1]
      - Ethernet IC: speed, PHY, WoL [1]
      - Opto IC: CTR, isolation voltage [1]
    """

    def __init__(self, db_manager=None):
        self.db = db_manager or DatabaseManager()
        self.all_plugins: List[IngestionPlugin] = []
        self.active_plugins: List[IngestionPlugin] = []

    def initialize(self):
        """Start up: connect DB, discover plugins."""
        self.db.connect()
        self.db.initialize_schema()

        # Auto-discover all plugins
        self.all_plugins = discover_plugins()
        self.active_plugins = get_available_plugins(
            self.all_plugins
        )

        # Start each active plugin
        for plugin in self.active_plugins:
            try:
                plugin.startup()
                logger.info("Started plugin: %s", plugin.PLUGIN_NAME)
            except Exception as e:
                logger.error(
                    "Failed to start %s: %s",
                    plugin.PLUGIN_NAME, str(e)
                )

        if not self.active_plugins:
            logger.warning("No active plugins available!")
        else:
            names = [p.PLUGIN_NAME for p in self.active_plugins]
            logger.info("Active plugins: %s", names)

    def shutdown(self):
        """Shut down all plugins and close DB."""
        for plugin in self.active_plugins:
            try:
                plugin.shutdown()
            except Exception:
                pass
        self.db.close()
        logger.info("Engine shut down.")

    def _classify_error(self, code):
        if code == 429:
            return "rate_limit"
        elif code in (401, 403):
            return "auth_error"
        elif code == 0:
            return "network_error"
        elif 400 <= code < 500:
            return "client_error"
        elif code >= 500:
            return "server_error"
        return "unknown"

    def _store_response(self, part_number, response,
                        store_data=True):
        """Store raw response and log errors."""
        self.db.store_raw_response(part_number, response)

        if response.is_error:
            self.db.log_api_error(
                api_source=response.api_source,
                endpoint_url=response.endpoint_url,
                http_status_code=response.http_status_code,
                error_type=self._classify_error(
                    response.http_status_code
                ),
                error_message=(
                    response.error_message or ""
                )[:500],
                part_number_query=part_number,
            )

    def ingest_part(self, part_number, manufacturer,
                    category) -> dict:
        """
        Ingest one IC part through all active plugins.

        General rule [1]: Always verify pin-to-pin compatibility,
        package footprint, voltage levels, and operating temperature
        range as the first-pass filter before diving into
        category-specific parameters.
        """
        if category not in Config.VALID_CATEGORIES:
            raise ValueError(f"Invalid category: {category}")

        logger.info("=" * 60)
        logger.info(
            "INGESTING: %s | %s | %s",
            part_number, manufacturer, category
        )
        logger.info("=" * 60)

        summary = {
            "part_number": part_number,
            "manufacturer": manufacturer,
            "category": category,
            "ic_master_id": None,
            "total_parts_found": 0,
            "total_substitutes_found": 0,
            "total_datasheets": 0,
            "sources_queried": [],
            "sources_with_results": [],
            "errors": [],
        }

        # Step 1: Create/update ic_master
        master_id = self.db.upsert_ic_master(
            part_number=part_number,
            manufacturer=manufacturer,
            category=category,
        )
        summary["ic_master_id"] = master_id

        best_datasheet = None
        best_description = None
        best_manufacturer = manufacturer

        # Step 2: Query each active plugin
        for plugin in self.active_plugins:
            plugin_name = plugin.PLUGIN_NAME
            summary["sources_queried"].append(plugin_name)

            # Check if plugin marks data as display-only
            display_only = getattr(plugin, "DISPLAY_ONLY", False)

            logger.info(
                "Querying %s for %s%s",
                plugin_name, part_number,
                " (display only)" if display_only else ""
            )

            try:
                # Search
                response = plugin.search_part(part_number)
                self._store_response(
                    part_number, response,
                    store_data=not display_only
                )

                if response.is_error:
                    summary["errors"].append(
                        f"{plugin_name}: "
                        f"{response.error_message}"
                    )
                    continue

                if not response.parts:
                    logger.info(
                        "%s: No results for %s",
                        plugin_name, part_number
                    )
                    continue

                summary["sources_with_results"].append(
                    plugin_name
                )

                # Store parts (skip if display-only)
                if not display_only:
                    for part in response.parts:
                        try:
                            self.db.store_supplier_part(
                                master_id, part
                            )
                            summary["total_parts_found"] += 1

                            if (part.datasheet_url
                                    and part.datasheet_url.strip()):
                                self.db.store_datasheet(
                                    master_id,
                                    part_number,
                                    part.datasheet_url,
                                    plugin_name,
                                )
                                summary["total_datasheets"] += 1

                                if not best_datasheet:
                                    best_datasheet = (
                                        part.datasheet_url
                                    )
                        except Exception as e:
                            logger.error(
                                "Store error: %s", str(e)
                            )

                # Update best info
                first = response.parts[0]
                if first.description and not best_description:
                    best_description = first.description
                if first.manufacturer and not best_manufacturer:
                    best_manufacturer = first.manufacturer
                if (first.datasheet_url
                        and not best_datasheet):
                    best_datasheet = first.datasheet_url

                # Substitutes
                try:
                    sub_response = plugin.get_substitutes(
                        part_number
                    )
                    if (not sub_response.is_error
                            and sub_response.substitutes
                            and not display_only):
                        for sub in sub_response.substitutes:
                            self.db.store_substitute_part(
                                master_id, sub
                            )
                            summary[
                                "total_substitutes_found"
                            ] += 1
                except Exception as e:
                    logger.debug(
                        "%s substitutes error: %s",
                        plugin_name, str(e)
                    )

            except Exception as e:
                logger.error(
                    "%s failed for %s: %s",
                    plugin_name, part_number, str(e)
                )
                summary["errors"].append(
                    f"{plugin_name}: {str(e)}"
                )

            # Polite delay between plugins
            time.sleep(0.3)

        # Step 3: Update ic_master with best data
        if best_datasheet or best_description:
            self.db.upsert_ic_master(
                part_number=part_number,
                manufacturer=best_manufacturer,
                category=category,
                datasheet_url=best_datasheet,
                description=best_description,
            )

        logger.info(
            "COMPLETE: %s — %d parts, %d subs, %d sheets "
            "from %s (%d errors)",
            part_number,
            summary["total_parts_found"],
            summary["total_substitutes_found"],
            summary["total_datasheets"],
            summary["sources_with_results"],
            len(summary["errors"]),
        )

        return summary

    def ingest_batch(self, parts_list) -> list:
        """Ingest multiple IC parts."""
        results = []
        total = len(parts_list)

        for idx, pi in enumerate(parts_list, 1):
            pn = pi.get("part_number", "?")
            logger.info("Processing %d/%d: %s", idx, total, pn)

            try:
                result = self.ingest_part(
                    pi["part_number"],
                    pi["manufacturer"],
                    pi["category"],
                )
                results.append(result)
            except Exception as e:
                logger.error("Failed %s: %s", pn, str(e))
                results.append({
                    "part_number": pn, "error": str(e)
                })

            # Delay between parts
            if idx < total:
                time.sleep(1.0)

        return results