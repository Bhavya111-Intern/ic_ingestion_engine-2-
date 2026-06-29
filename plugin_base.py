"""
plugin_base.py
==============
Abstract base class for all API source plugins.
Any new API source must implement this interface.

To add a new source:
  1. Create a new file in plugins/ directory
  2. Create a class that inherits from IngestionPlugin
  3. Implement all abstract methods
  4. The engine discovers it automatically — no other changes needed

Covers all 11 IC categories from specification [1]:
  Power IC, Memory IC, Flash IC, Scalar IC, Audio IC,
  USB IC, Sensor IC, Protection IC, MUX/Logic IC,
  Ethernet IC, Opto IC
"""

from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
from models import ApiResponse


class IngestionPlugin(ABC):
    """
    Abstract base class for API source plugins.

    Every plugin must define:
      - PLUGIN_NAME: unique identifier string
      - REQUIRES_API_KEY: whether an API key is needed
      - is_available(): check if plugin can run
      - search_part(): search for an IC part
      - get_substitutes(): find replacement parts (optional)
    """

    PLUGIN_NAME: str = "base"
    REQUIRES_API_KEY: bool = False
    PRIORITY: int = 50  # Lower = higher priority (0-100)

    @abstractmethod
    def is_available(self) -> bool:
        """
        Check if this plugin is ready to use.
        Should verify API keys, network access, etc.
        Returns True if the plugin can make requests.
        """
        pass

    @abstractmethod
    def search_part(self, part_number: str) -> ApiResponse:
        """
        Search for an IC part by part number.
        Must return an ApiResponse with populated .parts list.

        The search should return data relevant to IC category
        comparison parameters [1]:
          - Manufacturer, Part Number, Description
          - Datasheet URL, Product URL
          - Price, Stock/Availability
          - Lifecycle Status
          - Package Type
        """
        pass

    def get_substitutes(self, part_number: str) -> ApiResponse:
        """
        Search for substitute/replacement parts.
        Optional — default returns empty response.

        Substitutes should be compared using the general rule [1]:
        pin-to-pin compatibility, package footprint, voltage levels,
        and operating temperature range as the first-pass filter.
        """
        return ApiResponse(
            api_source=self.PLUGIN_NAME,
            endpoint_url="",
            http_status_code=200,
            response_json="{}",
            response_time_ms=0,
            is_error=False,
            error_message=None,
        )

    def startup(self):
        """
        Called once when the engine starts.
        Override to initialize connections, authenticate, etc.
        """
        pass

    def shutdown(self):
        """
        Called once when the engine stops.
        Override to close connections, clean up, etc.
        """
        pass

    def get_config_requirements(self) -> List[str]:
        """
        Return list of required environment variable names.
        Used for validation and user guidance.
        """
        return []

    def __repr__(self):
        available = "READY" if self.is_available() else "UNAVAILABLE"
        key_req = "key required" if self.REQUIRES_API_KEY else "no key"
        return (
            f"<Plugin '{self.PLUGIN_NAME}' "
            f"priority={self.PRIORITY} "
            f"{key_req} [{available}]>"
        )