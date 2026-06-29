#!/usr/bin/env python3
"""
run_ingestion.py
================
Entry point for the plugin-based IC ingestion engine.

Usage:
    python run_ingestion.py --demo
    python run_ingestion.py --part TPS54302 --manufacturer "Texas Instruments" --category "Power IC"

No code changes needed when APIs change —
just update or add plugins in the plugins/ directory.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argparse
import json
import logging
import os
import sys
from datetime import datetime

from config import Config
from database import DatabaseManager
from ingestion_engine import IngestionEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)8s] %(name)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(
            "ingestion.log", mode="a", encoding="utf-8"
        ),
    ],
)
logger = logging.getLogger(__name__)

# All 11 IC categories from specification [1]
SAMPLE_PARTS = [
    {"part_number": "TPS54302",    "manufacturer": "Texas Instruments",  "category": "Power IC"},
    {"part_number": "LM1117",      "manufacturer": "Texas Instruments",  "category": "Power IC"},
    {"part_number": "M24C02",      "manufacturer": "STMicroelectronics", "category": "Memory IC"},
    {"part_number": "AT24C256",    "manufacturer": "Microchip",          "category": "Memory IC"},
    {"part_number": "W25Q32JV",    "manufacturer": "Winbond",            "category": "Flash IC"},
    {"part_number": "GD25Q16C",    "manufacturer": "GigaDevice",         "category": "Flash IC"},
    {"part_number": "TAS5805M",    "manufacturer": "Texas Instruments",  "category": "Audio IC"},
    {"part_number": "ES8388",      "manufacturer": "Everest",            "category": "Audio IC"},
    {"part_number": "CH340G",      "manufacturer": "WCH",                "category": "USB IC"},
    {"part_number": "CP2102N",     "manufacturer": "Silicon Labs",       "category": "USB IC"},
    {"part_number": "INA226",      "manufacturer": "Texas Instruments",  "category": "Sensor IC"},
    {"part_number": "BME280",      "manufacturer": "Bosch",              "category": "Sensor IC"},
    {"part_number": "USBLC6-2SC6", "manufacturer": "STMicroelectronics", "category": "Protection IC"},
    {"part_number": "PRTR5V0U2X",  "manufacturer": "Nexperia",           "category": "Protection IC"},
    {"part_number": "TS5A3157",    "manufacturer": "Texas Instruments",  "category": "MUX / Logic IC"},
    {"part_number": "74HC4052",    "manufacturer": "Nexperia",           "category": "MUX / Logic IC"},
    {"part_number": "W5500",       "manufacturer": "WIZnet",             "category": "Ethernet IC"},
    {"part_number": "LAN8720A",    "manufacturer": "Microchip",          "category": "Ethernet IC"},
    {"part_number": "EL817",       "manufacturer": "Everlight",          "category": "Opto IC"},
    {"part_number": "PC817",       "manufacturer": "Sharp",              "category": "Opto IC"},
    {"part_number": "RTD2525BR",   "manufacturer": "Realtek",            "category": "Scalar IC"},
]


def print_summary(results):
    print("\n" + "=" * 100)
    print("INGESTION SUMMARY (Plugin Architecture)")
    print("=" * 100)
    print(
        f"{'Part Number':<18} {'Category':<18} {'Parts':<7} "
        f"{'Subs':<6} {'Sheets':<7} {'Sources':<30} {'Status'}"
    )
    print("-" * 100)

    for r in results:
        if "error" in r and "total_parts_found" not in r:
            print(
                f"{r.get('part_number', '?'):<18} {'—':<18} "
                f"{'—':<7} {'—':<6} {'—':<7} {'—':<30} "
                f"FAILED: {r['error'][:25]}"
            )
            continue

        sources = ", ".join(
            r.get("sources_with_results", [])
        ) or "none"
        errs = r.get("errors", [])
        status = "OK" if not errs else f"{len(errs)} err"

        print(
            f"{r['part_number']:<18} {r['category']:<18} "
            f"{r.get('total_parts_found', 0):<7} "
            f"{r.get('total_substitutes_found', 0):<6} "
            f"{r.get('total_datasheets', 0):<7} "
            f"{sources:<30} {status}"
        )

    print("=" * 100)


def verify_database(db):
    print("\n" + "=" * 70)
    print("DATABASE VERIFICATION")
    print("=" * 70)

    conn = db.conn
    cursor = conn.cursor()

    tables = [
        "ic_master", "api_raw_data", "supplier_parts",
        "substitute_parts", "datasheets", "api_error_log",
    ]
    for table in tables:
        try:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  {table:<25} {count:>6} records")
        except Exception:
            print(f"  {table:<25}  (not found)")

    # Category breakdown
    print(f"\n  Parts by IC Category [1]:")
    try:
        cursor.execute(
            """SELECT category, COUNT(*) as cnt
               FROM ic_master GROUP BY category
               ORDER BY category"""
        )
        for row in cursor.fetchall():
            print(f"    {row[0]:<20} {row[1]} parts")
    except Exception:
        pass

    # Data sources
    print(f"\n  Data Sources:")
    try:
        cursor.execute(
            """SELECT api_source, COUNT(*)
               FROM supplier_parts
               GROUP BY api_source
               ORDER BY COUNT(*) DESC"""
        )
        for row in cursor.fetchall():
            print(f"    {row[0]:<30} {row[1]} records")
    except Exception:
        pass

    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(
        description="IC Database — Plugin-Based Ingestion Engine",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--demo", action="store_true",
        help="Run with all 11 IC category samples [1]"
    )
    group.add_argument("--batch", type=str, help="JSON file")
    group.add_argument("--part", type=str, help="Part number")

    parser.add_argument(
        "--manufacturer", default="Unknown"
    )
    parser.add_argument(
        "--category", default="Power IC",
        choices=Config.VALID_CATEGORIES
    )
    parser.add_argument("--fresh", action="store_true",
                        help="Delete old DB first")

    args = parser.parse_args()

    if args.fresh:
        if os.path.exists(Config.DB_PATH):
            os.remove(Config.DB_PATH)

    if args.demo:
        parts = SAMPLE_PARTS
    elif args.batch:
        with open(args.batch, "r") as f:
            parts = json.load(f)
    else:
        parts = [{
            "part_number": args.part,
            "manufacturer": args.manufacturer,
            "category": args.category,
        }]

    print("=" * 70)
    print("IC DATABASE — PLUGIN-BASED INGESTION ENGINE")
    print(f"Started:  {datetime.now().isoformat()}")
    print(f"Database: {Config.DB_PATH}")
    print(f"Parts:    {len(parts)}")
    print("=" * 70)

    engine = IngestionEngine()
    engine.initialize()

    try:
        results = engine.ingest_batch(parts)
        print_summary(results)
        verify_database(engine.db)
    finally:
        engine.shutdown()

    print(f"\n[DONE] Database '{Config.DB_PATH}' is ready.")


if __name__ == "__main__":
    main()