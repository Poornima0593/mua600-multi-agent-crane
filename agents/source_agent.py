"""
agents/source_agent.py
======================
SourceAgent — monitors both source stations for part arrivals.

Responsibilities:
  - Read Source1 sensor (addr 17) and Source2 sensor (addr 18)
  - Report which sources currently have a part present
  - Each source has its X coordinate loaded from config (R3 Plug & Produce)

No Modbus writes. SourceAgent is read-only.
"""

import logging
from modbus.modbus_client import ModbusClient


class SourceAgent:
    """Monitors source sensors and reports part presence."""

    def __init__(self, client: ModbusClient, config: dict):
        self.client = client
        self.logger = logging.getLogger("SourceAgent")

        mb = config["modbus"]
        self._s1_sensor = mb["source1_sensor"]
        self._s2_sensor = mb["source2_sensor"]

        stations = config["stations"]
        self.x = {
            "source1": stations["source1"]["x"],
            "source2": stations["source2"]["x"],
        }

    def sense(self) -> dict:
        """
        Returns current sensor readings for both sources.

        Example return value:
            {"source1": 1, "source2": 0}
        """
        s1 = self.client.read(self._s1_sensor)
        s2 = self.client.read(self._s2_sensor)
        self.logger.debug(f"Sensors — Source1={s1}, Source2={s2}")
        return {"source1": s1, "source2": s2}

    def x_of(self, name: str) -> int:
        """Return the X coordinate for a named source (from config)."""
        return self.x[name]
