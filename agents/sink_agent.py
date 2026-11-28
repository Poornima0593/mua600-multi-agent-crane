"""
agents/sink_agent.py
====================
SinkAgent — represents the sink (exit) station.

Responsibilities:
  - Hold the sink's X coordinate (loaded from config, R3 Plug & Produce)
  - Track and log how many parts have been delivered
  - No Modbus write required for the sink itself

The Orchestrator calls sink.accept(pid) after the crane places a part.
"""

import logging


class SinkAgent:
    """Accepts finished parts and tracks delivery count."""

    def __init__(self, config: dict):
        self.logger    = logging.getLogger("SinkAgent")
        self.x         = config["stations"]["sink"]["x"]
        self._count    = 0
        self._deliveries: list[str] = []

    def accept(self, product_id: str):
        """Record a delivered part."""
        self._count += 1
        self._deliveries.append(product_id)
        self.logger.info(
            f"✅ Accepted {product_id} — total delivered: {self._count}"
        )

    @property
    def count(self) -> int:
        return self._count

    @property
    def deliveries(self) -> list:
        return list(self._deliveries)
