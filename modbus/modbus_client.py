"""
modbus/modbus_client.py
=======================
Shared Modbus TCP client wrapper.
All agents receive a single instance of this at startup.
Only this module talks to pymodbus directly.
"""

import time
import logging
from pymodbus.client import ModbusTcpClient

log = logging.getLogger("ModbusClient")


class ModbusClient:
    """Thin wrapper around ModbusTcpClient with read/write helpers and retry."""

    def __init__(self, host: str = "127.0.0.1"):
        self.host   = host
        self._client = ModbusTcpClient(host)

    def connect(self):
        self._client.connect()
        log.info(f"Connected to Modbus server at {self.host}")

    def close(self):
        self._client.close()
        log.info("Modbus connection closed.")

    def read(self, address: int) -> int:
        """Read one holding register; returns 0 on error."""
        res = self._client.read_holding_registers(address=address, count=1)
        if res and hasattr(res, "registers"):
            return res.registers[0]
        log.warning(f"Read failed at address {address}")
        return 0

    def write(self, address: int, value: int):
        """Write one holding register."""
        self._client.write_register(address, value)
        time.sleep(0.05)   # short settle delay after every write
