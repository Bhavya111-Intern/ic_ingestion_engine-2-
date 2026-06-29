"""
plugin_registry.py
==================
Automatically discovers and loads all plugins from the plugins/ directory.
No manual registration needed — just drop a file into plugins/.

Adding a new API source:
  1. Create plugins/my_new_source.py
  2. Define a class inheriting from IngestionPlugin
  3. Restart the engine — it auto-discovers the new plugin
"""

import os
import sys
import importlib
import inspect
import logging
from typing import List

from plugin_base import IngestionPlugin

logger = logging.getLogger(__name__)

PLUGINS_DIR = os.path.join(os.path.dirname(__file__), "plugins")


def discover_plugins() -> List[IngestionPlugin]:
    """
    Scan the plugins/ directory and instantiate all
    classes that inherit from IngestionPlugin.
    Returns a list of plugin instances sorted by priority.
    """
    plugins = []

    if not os.path.exists(PLUGINS_DIR):
        os.makedirs(PLUGINS_DIR)
        logger.warning("Created empty plugins/ directory.")
        return plugins

    # Add plugins dir to Python path
    if PLUGINS_DIR not in sys.path:
        sys.path.insert(0, PLUGINS_DIR)

    # Also add parent dir for imports
    parent_dir = os.path.dirname(PLUGINS_DIR)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

    # Scan for .py files in plugins/
    for filename in sorted(os.listdir(PLUGINS_DIR)):
        if not filename.endswith(".py"):
            continue
        if filename.startswith("_"):
            continue

        module_name = filename[:-3]  # Remove .py

        try:
            # Import the module
            module = importlib.import_module(f"plugins.{module_name}")

            # Find all classes that inherit from IngestionPlugin
            for name, obj in inspect.getmembers(module, inspect.isclass):
                if (issubclass(obj, IngestionPlugin)
                        and obj is not IngestionPlugin):
                    try:
                        instance = obj()
                        plugins.append(instance)
                        logger.info(
                            "Discovered plugin: %s (priority=%d)",
                            instance.PLUGIN_NAME,
                            instance.PRIORITY
                        )
                    except Exception as e:
                        logger.error(
                            "Failed to instantiate plugin %s: %s",
                            name, str(e)
                        )

        except Exception as e:
            logger.error(
                "Failed to load plugin module %s: %s",
                module_name, str(e)
            )

    # Sort by priority (lower number = higher priority)
    plugins.sort(key=lambda p: p.PRIORITY)

    logger.info(
        "Loaded %d plugins: %s",
        len(plugins),
        [p.PLUGIN_NAME for p in plugins]
    )

    return plugins


def get_available_plugins(
    plugins: List[IngestionPlugin],
) -> List[IngestionPlugin]:
    """
    Filter plugins to only those that are currently available
    (have valid credentials, network access, etc.).
    """
    available = []
    for plugin in plugins:
        try:
            if plugin.is_available():
                available.append(plugin)
                logger.info("Plugin available: %s", plugin.PLUGIN_NAME)
            else:
                logger.info(
                    "Plugin unavailable: %s", plugin.PLUGIN_NAME
                )
        except Exception as e:
            logger.warning(
                "Plugin availability check failed for %s: %s",
                plugin.PLUGIN_NAME, str(e)
            )

    return available