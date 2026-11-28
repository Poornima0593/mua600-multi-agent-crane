"""
agents/part_agent.py
====================
PartAgent — represents a single physical part moving through the cell.

Correct routes
--------------
  Type-1 (source1): pick → Process1 → Sink
  Type-2 (source2): pick → Process2 → Process1 → Sink

Plan format (list of step dicts):
    [
      {"action": "pick",    "source": "source1", "vac_mode": 1},
      {"action": "process", "station": "P1"},
      {"action": "deliver", "station": "sink"},
    ]
"""

import logging


class PartAgent:
    """Owns a part's identity and its route through the cell."""

    def __init__(self, product_id: str, part_type: int,
                 source: str, vac_mode: int):
        self.product_id = product_id
        self.part_type  = part_type
        self.source     = source
        self.vac_mode   = vac_mode
        self.logger     = logging.getLogger(f"PartAgent[{product_id}]")

        self._plan = self._build_plan()
        self.logger.info(
            f"Created — type={part_type}, source={source}, plan={self._plan}"
        )

    def _build_plan(self) -> list:
        """
        Type-1 (source1): pick → P1 → sink
        Type-2 (source2): pick → P2 → P1 → sink
        """
        plan = [{"action": "pick", "source": self.source, "vac_mode": self.vac_mode}]

        if self.part_type == 1:
            # Source1 → Process1 → Sink
            plan.append({"action": "process", "station": "P1"})

        elif self.part_type == 2:
            # Source2 → Process2 → Process1 → Sink
            plan.append({"action": "process", "station": "P2"})
            plan.append({"action": "process", "station": "P1"})

        plan.append({"action": "deliver", "station": "sink"})
        return plan

    @property
    def plan(self) -> list:
        return list(self._plan)

    def reroute(self, failed_station: str, new_station: str):
        """
        R4 — Failure recovery: replace a failed process station
        with an alternative in the plan.
        """
        for step in self._plan:
            if step.get("action") == "process" and step["station"] == failed_station:
                step["station"] = new_station
                self.logger.warning(
                    f"Rerouted: {failed_station} → {new_station} (R4 failure recovery)"
                )
                return
        self.logger.error(
            f"reroute() called but station {failed_station} not found in plan"
        )

    def __repr__(self):
        return (
            f"PartAgent(id={self.product_id}, type={self.part_type}, "
            f"source={self.source}, plan={self._plan})"
        )