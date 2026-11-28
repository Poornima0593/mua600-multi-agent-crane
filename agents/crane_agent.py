import time
import logging
from modbus.modbus_client import ModbusClient


class CraneAgent:
    """Physical crane controller. Knows coordinates, not parts."""

    def __init__(self, client: ModbusClient, config: dict):
        self.client = client
        self.logger = logging.getLogger("CraneAgent")

        mb = config["modbus"]
        self._set_x = mb["crane_set_x"]
        self._set_y = mb["crane_set_y"]
        self._vac = mb["crane_vacuum"]
        self._pos_x = mb["crane_pos_x"]
        self._pos_y = mb["crane_pos_y"]

        self._travel_y = config["travel_y"]
        self._pick_y = config["pick_y"]

    @property
    def position(self) -> tuple:
        try:
            return self.client.read(self._pos_x), self.client.read(self._pos_y)
        except Exception as e:
            self.logger.error(f"Modbus position read failed: {e}")
            return -999, -999

    def move_to(self, x: int, y: int, timeout: float = 15.0) -> bool:
        try:
            self.client.write(self._set_x, x)
            self.client.write(self._set_y, y)
        except Exception as e:
            self.logger.error(f"Modbus write failed while moving to ({x},{y}): {e}")
            return False

        t0 = time.time()

        while time.time() - t0 < timeout:
            px, py = self.position

            if px == -999 or py == -999:
                return False

            if abs(px - x) <= 2 and abs(py - y) <= 2:
                return True

            time.sleep(0.05)

        self.logger.warning(
            f"Timeout moving to ({x},{y}) — current position: {self.position}"
        )
        return False

    def _safe_move_x(self, target_x: int) -> bool:
        curr_x, _ = self.position

        if curr_x == -999:
            return False

        ok1 = self.move_to(curr_x, self._travel_y)
        if not ok1:
            return False

        ok2 = self.move_to(target_x, self._travel_y)
        return ok2

    def set_vacuum(self, val: int) -> bool:
        try:
            self.client.write(self._vac, val)
            return True
        except Exception as e:
            self.logger.error(f"Modbus vacuum write failed: {e}")
            return False

    def pick(self, station_x: int, vac_mode: int) -> bool:
        ok = self._safe_move_x(station_x)
        if not ok:
            return False

        ok = self.move_to(station_x, self._pick_y)
        if not ok:
            return False

        self.set_vacuum(vac_mode)

        ok = self.move_to(station_x, self._travel_y)

        self.logger.info(
            f"Pick at X={station_x} vac={vac_mode} — {'OK' if ok else 'TIMEOUT'}"
        )
        return ok

    def place(self, station_x: int) -> bool:
        ok = self._safe_move_x(station_x)
        if not ok:
            return False

        ok = self.move_to(station_x, self._pick_y)
        if not ok:
            return False

        self.set_vacuum(0)

        ok = self.move_to(station_x, self._travel_y)

        self.logger.info(
            f"Place at X={station_x} — {'OK' if ok else 'TIMEOUT'}"
        )
        return ok