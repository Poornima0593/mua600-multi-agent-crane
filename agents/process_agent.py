"""
agents/process_agent.py
=======================
ProcessAgent — owns one physical process station (P1 or P2).

Responsibilities:
  - Own run, isRunning, and sensor Modbus registers for its station
  - Start a process and wait for completion
  - Report station state (has_part, is_running, is_clear)
  - Raise failure signal if process times out (R4)
  - X coordinate loaded from config (R3 Plug & Produce)

Instantiated twice: once for P1, once for P2.
"""

import time
import logging
from modbus.modbus_client import ModbusClient


class ProcessAgent:
    """Manages one process station. Owns its own Modbus signals exclusively."""

    def __init__(self, client: ModbusClient, name: str, config: dict):
        self.client = client
        self.name   = name
        self.logger = logging.getLogger(f"ProcessAgent[{name}]")

        key = f"p{name[-1]}"   # "P1" → "p1", "P2" → "p2"
        mb  = config["modbus"]
        self._run_addr     = mb[f"{key}_run"]
        self._running_addr = mb[f"{key}_running"]
        self._sensor_addr  = mb[f"{key}_sensor"]

        station_key = f"process{name[-1]}"   # "P1" → "process1"
        self.x = config["stations"][station_key]["x"]

    # ── status properties ─────────────────────────────────────
    @property
    def has_part(self) -> bool:
        return self.client.read(self._sensor_addr) == 1

    @property
    def is_running(self) -> bool:
        return self.client.read(self._running_addr) == 1

    @property
    def is_clear(self) -> bool:
        """True when the station has no part and is not running."""
        return not self.has_part and not self.is_running

    def state(self) -> dict:
        """Snapshot of current station status, passed to LLM planner."""
        return {
            "name":       self.name,
            "has_part":   self.has_part,
            "is_running": self.is_running,
            "is_clear":   self.is_clear,
        }

    # ── process execution ─────────────────────────────────────
    def run_process(self, timeout: float = 15.0) -> bool:
        """
        Pulse the run register, then wait for isRunning to go 1 → 0.
        Returns True on completion, False on timeout (failure signal for R4).
        """
        if not self.has_part:
            self.logger.warning("Tried to start process but no part present!")
            return False

        # Pulse: write 1, short wait, write 0
        self.client.write(self._run_addr, 1)
        time.sleep(0.15)
        self.client.write(self._run_addr, 0)

        t0 = time.time()
        # Wait for isRunning to go HIGH (process started)
        while self.client.read(self._running_addr) == 0:
            if time.time() - t0 > timeout:
                self.logger.error(f"{self.name}: process never started (timeout)")
                return False
            time.sleep(0.05)

        # Wait for isRunning to go LOW (process finished)
        while self.client.read(self._running_addr) == 1:
            if time.time() - t0 > timeout:
                self.logger.error(f"{self.name}: process did not finish (timeout)")
                return False
            time.sleep(0.05)

        self.logger.info(f"{self.name} process finished OK")
        return True

    def wait_until_clear(self, timeout: float = 30.0):
        """Block until sensor reads 0 (part has left the station)."""
        t0 = time.time()
        while self.has_part:
            if time.time() - t0 > timeout:
                self.logger.warning(f"{self.name}: wait_until_clear timed out")
                return
            time.sleep(0.1)
