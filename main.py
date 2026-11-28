"""
main.py
=======
Orchestrator — MUA600 crane multi-agent system.
Demonstrates R1 through R5 in a single run.

R5 flow:
  1. User types a natural language production order
  2. LLM interprets it → {"source1": N, "source2": M}
  3. System generates and processes exactly those parts
  4. On each part, LLM decides routing from live simulation state

Routes
------
  Type-1 (source1): Source1 → Process1 → Sink
  Type-2 (source2): Source2 → Process2 → Process1 → Sink

R3 — config swap triggers after R3_TRIGGER_AFTER deliveries
R4 — P1 deliberately fails on SOURCE1 part number R4_FAIL_ON_PART
"""

import json
import copy
import csv
import time
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

from modbus.modbus_client import ModbusClient
from agents.crane_agent   import CraneAgent
from agents.source_agent  import SourceAgent
from agents.process_agent import ProcessAgent
from agents.sink_agent    import SinkAgent
from agents.part_agent    import PartAgent
from agents.llm_planner   import LLMPlannerAgent

# ─────────────────────────────────────────────
#  CONFIGURATION
# ─────────────────────────────────────────────
load_dotenv()
# ── LLM provider — set LLM_PROVIDER=gemini or groq in .env ───
LLM_PROVIDER  = os.environ.get("LLM_PROVIDER", "gemini").lower()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GROQ_API_KEY   = os.environ.get("GROQ_API_KEY", "")
API_KEY        = GROQ_API_KEY if LLM_PROVIDER == "groq" else GEMINI_API_KEY
CONFIG_PATH  = Path("config/locations.json")
LOG_PATH     = Path("crane_log.csv")
SIM_EXE_PATH = Path(os.environ.get("SIM_EXE_PATH", r"C:\Users\Poornima Sarwadi\Documents\MAU600_Project\simulation\Simulation.exe"))

# ── R3: Plug & Produce ────────────────────────────────────────
DEMO_R3          = True
R3_TRIGGER_AFTER = 2       # swap config after this many deliveries
R3_NEW_P1_X      = 500     # new Process1 X coordinate

# ── R4: Failure recovery ──────────────────────────────────────
DEMO_R4          = True
R4_FAIL_ON_PART  = 3       # fail P1 on this Source1 part number

# ─────────────────────────────────────────────
#  LOGGING
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("Orchestrator")


# ─────────────────────────────────────────────
#  CSV LOGGER
# ─────────────────────────────────────────────
class CraneLogger:
    COLUMNS = ["product_id", "timestamp", "x", "y", "vacuum", "event", "llm_reason"]

    def __init__(self, path: Path):
        self.path = path
        if not path.exists():
            with path.open("w", newline="") as f:
                csv.writer(f).writerow(self.COLUMNS)

    def record(self, pid, x, y, vac, event="", reason=""):
        ts = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        with self.path.open("a", newline="") as f:
            csv.writer(f).writerow([pid, ts, x, y, vac, event, reason])
        log.info(f"  📋 {event} | X={x} Y={y} VAC={vac}")


# ─────────────────────────────────────────────
#  ORCHESTRATOR
# ─────────────────────────────────────────────
class Orchestrator:

    def __init__(self):
        with CONFIG_PATH.open() as f:
            self.config = json.load(f)
        self._config_backup = copy.deepcopy(self.config)

        self._sim_process = self._start_simulation()

        self.modbus  = ModbusClient(host=self.config["modbus"]["host"])
        self.modbus.connect()

        self.crane   = CraneAgent(self.modbus, self.config)
        self.sources = SourceAgent(self.modbus, self.config)
        self.p1      = ProcessAgent(self.modbus, "P1", self.config)
        self.p2      = ProcessAgent(self.modbus, "P2", self.config)
        self.sink    = SinkAgent(self.config)
        self.planner = LLMPlannerAgent(api_key=API_KEY)
        self.csv_log = CraneLogger(LOG_PATH)

        self._counter         = {"source1": 0, "source2": 0}
        self._total_delivered = 0
        self._r3_done         = False
        self._gen_reg         = {
            "source1": self.config["modbus"].get("source1_generate", 6),
            "source2": self.config["modbus"].get("source2_generate", 7),
        }
        self._sens_reg        = {
            "source1": self.config["modbus"]["source1_sensor"],
            "source2": self.config["modbus"]["source2_sensor"],
        }

    # ── simulation ─────────────────────────────────────────────
    def _start_simulation(self):
        if not SIM_EXE_PATH.exists():
            log.warning(f"Simulation.exe not found — start it manually.")
            return None
        log.info("Starting simulation...")
        proc = subprocess.Popen([str(SIM_EXE_PATH)])
        log.info("Waiting 4 seconds for simulation to load...")
        time.sleep(4)
        return proc

    def _stop_simulation(self):
        if self._sim_process and self._sim_process.poll() is None:
            log.info("Closing simulation...")
            self._sim_process.terminate()
            try:
                self._sim_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._sim_process.kill()
            log.info("Simulation closed.")

    # ── R3: config swap ────────────────────────────────────────
    def _do_r3_swap(self):
        old_x = self.config["stations"]["process1"]["x"]
        self.config["stations"]["process1"]["x"] = R3_NEW_P1_X
        self.p1.x = R3_NEW_P1_X
        with CONFIG_PATH.open("w") as f:
            json.dump(self.config, f, indent=2)
        log.info(f"\n{'='*55}")
        log.info(f"  🔧 R3 — PLUG & PRODUCE CONFIG SWAP")
        log.info(f"     Process1 X: {old_x} → {R3_NEW_P1_X}")
        log.info(f"     config/locations.json updated — zero code changes")
        log.info(f"{'='*55}\n")
        self._r3_done = True

    def _restore_config(self):
        with CONFIG_PATH.open("w") as f:
            json.dump(self._config_backup, f, indent=2)
        log.info("  🔧 Config restored to original values")

    # ── auto-generate ──────────────────────────────────────────
    def _pulse_generate(self, source: str):
        reg = self._gen_reg[source]
        self.modbus.write(reg, 0)
        time.sleep(0.05)
        self.modbus.write(reg, 1)
        time.sleep(0.15)
        self.modbus.write(reg, 0)
        log.info(f"  🔧 Part generated at {source.upper()} (reg {reg})")

    def _wait_for_sensor(self, source: str, timeout: float = 5.0) -> bool:
        reg      = self._sens_reg[source]
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.modbus.read(reg) == 1:
                return True
            time.sleep(0.1)
        return False

    def _source_is_empty(self, source: str) -> bool:
        return self.modbus.read(self._sens_reg[source]) == 0

    # ── system state ───────────────────────────────────────────
    def _system_state(self) -> dict:
        sensors = self.sources.sense()
        return {
            "source1": sensors["source1"],
            "source2": sensors["source2"],
            "P1": self.p1.state(),
            "P2": self.p2.state(),
        }

    # ── agent lookups ──────────────────────────────────────────
    def _process_agent(self, name: str) -> ProcessAgent:
        return self.p1 if name == "P1" else self.p2

    def _alt_station(self, name: str) -> str:
        return "P2" if name == "P1" else "P1"

    # ── LLM routing decision ───────────────────────────────────
    def _get_decision(self) -> dict:
        state    = self._system_state()
        decision = self.planner.decide(state)
        if "429" in str(decision.get("reason", "")):
            log.warning("  ⚠  Rate limited — waiting 60 seconds...")
            time.sleep(60)
            decision = self.planner.decide(self._system_state())
        return decision

    # ── execute routing decision ───────────────────────────────
    def _execute(self, decision: dict):
        action = decision.get("action", "wait")
        reason = decision.get("reason", "")

        if action == "wait":
            time.sleep(0.3)
            return

        source   = decision["source"]
        vac_mode = int(decision.get("vac_mode", 1))

        self._counter[source] += 1
        pid  = f"{source.upper()}-{self._counter[source]}"
        part = PartAgent(
            product_id=pid,
            part_type=1 if source == "source1" else 2,
            source=source,
            vac_mode=vac_mode,
        )

        route = " → ".join(
            s.get("station", s.get("source", "")) for s in part.plan
        )
        log.info(f"\n{'='*55}")
        log.info(f"  🤖 LLM routing → pick from {source.upper()}")
        log.info(f"  💬 {reason}")
        log.info(f"  📦 {pid} | Route: {route}")
        log.info(f"{'='*55}")
        self._run_plan(part, reason)

    # ── run part plan ──────────────────────────────────────────
    def _run_plan(self, part: PartAgent, reason: str):
        for step in part.plan:
            action = step["action"]

            if action == "pick":
                source_x = self.sources.x_of(step["source"])
                log.info(f"  🏗  Picking from {step['source'].upper()} (X={source_x})")
                ok = self.crane.pick(source_x, step["vac_mode"])
                cx, cy = self.crane.position
                self.csv_log.record(part.product_id, cx, cy,
                                    step["vac_mode"], "picked_from_source", reason)
                if not ok:
                    log.warning("  ⚠  Pick failed — retrying once...")
                    ok = self.crane.pick(source_x, step["vac_mode"])
                    if not ok:
                        log.error(f"  ❌ Retry failed — dropping {part.product_id}")
                        self.crane.set_vacuum(0)
                        self.csv_log.record(part.product_id, cx, cy, 0,
                                            "pick_failed_dropped", reason)
                        return

            elif action == "process":
                station_name = step["station"]
                proc         = self._process_agent(station_name)

                t0 = time.time()
                while not proc.is_clear and time.time() - t0 < 30:
                    log.info(f"  ⏳ Waiting for {station_name} to clear...")
                    time.sleep(0.5)

                log.info(f"  🏗  Placing at {station_name} (X={proc.x})")
                self.crane.place(proc.x)
                cx, cy = self.crane.position
                self.csv_log.record(part.product_id, cx, cy, 0,
                                    f"placed_at_{station_name}", reason)

                # ── R4: deliberate failure ─────────────────────
                is_r4_trigger = (
                    DEMO_R4
                    and station_name == "P1"
                    and part.source == "source1"
                    and self._counter["source1"] == R4_FAIL_ON_PART
                )
                if is_r4_trigger:
                    log.info(f"\n{'='*55}")
                    log.info(f"  💥 R4 — FAILURE RECOVERY DEMO")
                    log.info(f"     Simulating P1 failure on {part.product_id}")
                    log.info(f"     Process NOT started → timeout → reroute")
                    log.info(f"{'='*55}")
                    success = False
                else:
                    log.info(f"  ⚙  {station_name} processing...")
                    success = proc.run_process()

                if not success:
                    alt_name = self._alt_station(station_name)
                    alt_proc = self._process_agent(alt_name)
                    log.warning(f"  ❌ {station_name} failed — rerouting to {alt_name}")
                    part.reroute(station_name, alt_name)
                    self.csv_log.record(part.product_id, cx, cy, 0,
                                        f"rerouted_to_{alt_name}", reason)
                    t0 = time.time()
                    while not alt_proc.is_clear and time.time() - t0 < 30:
                        time.sleep(0.5)
                    log.info(f"  🏗  Placing at {alt_name} (X={alt_proc.x})")
                    self.crane.place(alt_proc.x)
                    log.info(f"  ⚙  {alt_name} processing...")
                    alt_proc.run_process()
                    log.info(f"  🏗  Picking from {alt_name}")
                    ok = self.crane.pick(alt_proc.x, part.vac_mode)
                    picked_from = alt_name
                else:
                    log.info(f"  ✅ {station_name} done — picking part")
                    ok = self.crane.pick(proc.x, part.vac_mode)
                    picked_from = station_name

                cx, cy = self.crane.position
                self.csv_log.record(part.product_id, cx, cy, part.vac_mode,
                                    f"picked_from_{picked_from}", reason)
                if not ok:
                    log.error(f"  ❌ Pick after {picked_from} failed — dropping")
                    self.crane.set_vacuum(0)
                    self.csv_log.record(part.product_id, cx, cy, 0,
                                        "post_process_pick_failed", reason)
                    return

            elif action == "deliver":
                log.info(f"  🏗  Delivering to Sink (X={self.sink.x})")
                self.crane.place(self.sink.x)
                cx, cy = self.crane.position
                self.sink.accept(part.product_id)
                self.csv_log.record(part.product_id, cx, cy, 0,
                                    "delivered_to_sink", reason)
                self._total_delivered += 1
                log.info(f"  ✅ {part.product_id} delivered (total: {self.sink.count})")

                if DEMO_R3 and not self._r3_done \
                        and self._total_delivered >= R3_TRIGGER_AFTER:
                    self._do_r3_swap()

    # ── main run ───────────────────────────────────────────────
    def run(self):
        log.info(f"\n{'='*55}")
        log.info("  MUA600 CRANE MULTI-AGENT SYSTEM — Grade A")
        log.info(f"  R3 demo: {'ON' if DEMO_R3 else 'OFF'} "
                 f"(after {R3_TRIGGER_AFTER} deliveries)")
        log.info(f"  R4 demo: {'ON' if DEMO_R4 else 'OFF'} "
                 f"(fails SOURCE1-{R4_FAIL_ON_PART})")
        log.info(f"{'='*55}\n")

        # ── Step 1: get production order from user ─────────────
        print("\n" + "="*55)
        print("  PRODUCTION ORDER")
        print("  Type your order in natural language.")
        print("  Example: '2 parts from source 1 and 1 from source 2'")
        print("="*55)
        user_input = input("  Your order: ").strip()

        # ── Step 2: LLM interprets the order ──────────────────
        print("\n  🤖 Sending order to LLM for interpretation...")
        order = self.planner.interpret_order(user_input)

        if "429" in str(order.get("summary", "")):
            log.warning("Rate limited — waiting 60 seconds...")
            time.sleep(60)
            order = self.planner.interpret_order(user_input)

        n_source1 = int(order.get("source1", 0))
        n_source2 = int(order.get("source2", 0))

        print(f"\n{'='*55}")
        print(f"  ✅ LLM understood: {order.get('summary', '')}")
        print(f"     Source1 (Type-1): {n_source1} parts")
        print(f"     Source2 (Type-2): {n_source2} parts")
        print(f"{'='*55}\n")

        if n_source1 == 0 and n_source2 == 0:
            log.error("No parts to produce. Exiting.")
            self._finish()
            return

        # ── Step 3: build generation queue ────────────────────
        # Interleave source1 and source2 for a more interesting demo
        queue = []
        for i in range(max(n_source1, n_source2)):
            if i < n_source1:
                queue.append("source1")
            if i < n_source2:
                queue.append("source2")

        log.info(f"  Production queue: {queue}\n")

        # ── Step 4: execute queue ──────────────────────────────
        try:
            for source in queue:
                # Wait until source is empty before generating
                while not self._source_is_empty(source):
                    time.sleep(0.3)

                log.info(f"\n  🔄 Generating part at {source.upper()}...")
                self._pulse_generate(source)
                appeared = self._wait_for_sensor(source)
                if not appeared:
                    log.error(f"  ❌ Part did not appear at {source} — skipping")
                    continue

                # LLM decides routing from live state
                decision = self._get_decision()
                self._execute(decision)
                time.sleep(0.5)

        except KeyboardInterrupt:
            log.info("Stopped by user.")
        finally:
            self._finish()

    def _finish(self):
        self._restore_config()
        log.info(f"\n{'='*55}")
        log.info("  SESSION COMPLETE")
        log.info(f"  Source1 parts : {self._counter['source1']}")
        log.info(f"  Source2 parts : {self._counter['source2']}")
        log.info(f"  Sink total    : {self.sink.count}")
        log.info(f"{'='*55}")
        self.modbus.close()
        self._stop_simulation()


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────
if __name__ == "__main__":
    if not API_KEY:
        raise EnvironmentError(
            f"{LLM_PROVIDER.upper()}_API_KEY not set. Add it to your .env file."
        )
    Orchestrator().run()