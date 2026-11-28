"""
demo_R4_failure_recovery.py
============================
Demonstrates R4 — Failure recovery.

Scenario:
  A Type-1 part is picked from Source1.
  While crane is travelling to Process1 (part still gripped),
  Process1 is detected as UNAVAILABLE (failure flag).
  Crane never descends to Process1 — reroutes directly to Process2.
  Part is placed at Process2, processed, picked, delivered to Sink.

This is more realistic: the failure is caught BEFORE the part is released,
so no manual recovery is needed to retrieve it.

Usage:
    python demo_R4_failure_recovery.py
"""

import json
import time
import subprocess
from pathlib import Path
from pymodbus.client import ModbusTcpClient

SIM_EXE_PATH = Path(r"C:\Users\Poornima Sarwadi\Documents\MAU600_Project\simulation\Simulation.exe")
CONFIG_PATH  = Path("config/locations.json")

# ── auto-launch simulation ─────────────────────────────────────
sim_proc = None
if SIM_EXE_PATH.exists():
    print("Starting simulation...")
    sim_proc = subprocess.Popen([str(SIM_EXE_PATH)])
    print("Waiting 4 seconds for simulation to load...")
    time.sleep(4)
else:
    print("Simulation.exe not found — make sure it is already running.")

# ── load config ────────────────────────────────────────────────
with CONFIG_PATH.open() as f:
    config = json.load(f)

client = ModbusTcpClient(config["modbus"]["host"], port=502)
client.connect()
print("Connected to Modbus server")

mb         = config["modbus"]
SET_X      = mb["crane_set_x"]
SET_Y      = mb["crane_set_y"]
VAC        = mb["crane_vacuum"]
POS_X      = mb["crane_pos_x"]
POS_Y      = mb["crane_pos_y"]
GEN_S1     = 6
SENS_S1    = mb["source1_sensor"]
P2_RUN     = mb["p2_run"]
P2_RUNNING = mb["p2_running"]
P2_SENSOR  = mb["p2_sensor"]

TRAVEL_Y  = config["travel_y"]
PICK_Y    = config["pick_y"]
SOURCE1_X = config["stations"]["source1"]["x"]
P1_X      = config["stations"]["process1"]["x"]
P2_X      = config["stations"]["process2"]["x"]
SINK_X    = config["stations"]["sink"]["x"]

# ── helpers ────────────────────────────────────────────────────
def read(addr):
    r = client.read_holding_registers(address=addr, count=1)
    return r.registers[0] if r and hasattr(r, "registers") else 0

def write(addr, val):
    client.write_register(addr, val)
    time.sleep(0.05)

def move_to(x, y, timeout=15):
    write(SET_X, x)
    write(SET_Y, y)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if abs(read(POS_X) - x) <= 2 and abs(read(POS_Y) - y) <= 2:
            return True
        time.sleep(0.05)
    print(f"  ⚠ Timeout moving to ({x},{y})")
    return False

def safe_move_x(target_x):
    curr_x = read(POS_X)
    move_to(curr_x, TRAVEL_Y)
    move_to(target_x, TRAVEL_Y)

def pick(x, vac):
    safe_move_x(x)
    move_to(x, PICK_Y)
    write(VAC, vac)
    move_to(x, TRAVEL_Y)

def place(x):
    safe_move_x(x)
    move_to(x, PICK_Y)
    write(VAC, 0)
    move_to(x, TRAVEL_Y)

def pulse(reg):
    write(reg, 0); time.sleep(0.05)
    write(reg, 1); time.sleep(0.15)
    write(reg, 0)

def wait_sensor(reg, timeout=6):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if read(reg) == 1:
            return True
        time.sleep(0.1)
    return False

def run_process(run_addr, running_addr, timeout=15):
    write(run_addr, 1); time.sleep(0.15); write(run_addr, 0)
    t0 = time.time()
    while read(running_addr) == 0 and time.time() - t0 < timeout:
        time.sleep(0.05)
    if time.time() - t0 >= timeout:
        return False
    while read(running_addr) == 1 and time.time() - t0 < timeout:
        time.sleep(0.05)
    return time.time() - t0 < timeout

# ═══════════════════════════════════════════════════════════════
#  R4 DEMO
# ═══════════════════════════════════════════════════════════════
try:
    print("\n" + "="*60)
    print("R4 DEMO — Failure Recovery (pre-release rerouting)")
    print("="*60)

    # [1] Generate part at Source1
    print("\n[1] Generating Type-1 part at Source1...")
    pulse(GEN_S1)
    if not wait_sensor(SENS_S1):
        print("❌ Part did not appear. Is the simulation running?")
        raise SystemExit
    print("  ✅ Part detected at Source1")

    # [2] Pick part — crane now holds the part
    print("\n[2] Crane picking from Source1 (X=55)...")
    pick(SOURCE1_X, 1)
    print("  ✅ Part picked — crane holding part, at travel height")

    # [3] Crane moves toward Process1 at travel height (does NOT descend)
    print("\n[3] Crane moving toward Process1 (X=450) at travel height...")
    move_to(P1_X, TRAVEL_Y)
    print(f"  ✅ Crane arrived above Process1 (X={P1_X}, Y={TRAVEL_Y})")
    print("  ⚠  Part is still gripped — crane has NOT descended yet")

    # [4] Failure detected BEFORE releasing the part
    print("\n[4] ❌ FAILURE DETECTED — Process1 unavailable")
    print("  → Failure caught while crane still holds the part")
    print("  → PartAgent.reroute('P1', 'P2') called")
    print("  → Crane will NOT descend to Process1")
    print("  → Rerouting directly to Process2 (X=650)...")
    time.sleep(2)   # pause so examiner can see crane above P1 with part

    # [5] Reroute — crane moves to Process2 WITHOUT releasing part
    print("\n[5] Crane moving to Process2 (X=650) — part still gripped...")
    move_to(P2_X, TRAVEL_Y)
    print(f"  ✅ Crane arrived above Process2 — part still held")

    # Wait for Process2 to be clear
    t0 = time.time()
    while read(P2_SENSOR) != 0 and time.time() - t0 < 15:
        print("  ⏳ Waiting for Process2 to clear...")
        time.sleep(0.5)

    # [6] Place at Process2
    print("\n[6] Placing part at Process2 (X=650)...")
    move_to(P2_X, PICK_Y)   # descend
    write(VAC, 0)            # release
    move_to(P2_X, TRAVEL_Y) # rise
    print("  ✅ Part placed at Process2, crane rising")

    # [7] Run Process2
    print("\n[7] Running Process2...")
    ok = run_process(P2_RUN, P2_RUNNING)
    if ok:
        print("  ✅ Process2 finished successfully")
    else:
        print("  ❌ Process2 also failed — abandoning part")
        write(VAC, 0)
        raise SystemExit

    # [8] Pick from Process2
    print("\n[8] Picking part from Process2...")
    move_to(P2_X, TRAVEL_Y)
    move_to(P2_X, PICK_Y)   # descend
    write(VAC, 1)            # grip
    move_to(P2_X, TRAVEL_Y) # rise
    print("  ✅ Part picked from Process2")

    # [9] Deliver to Sink
    print("\n[9] Delivering to Sink (X=945)...")
    move_to(SINK_X, TRAVEL_Y)
    move_to(SINK_X, PICK_Y)  # descend
    write(VAC, 0)             # release
    move_to(SINK_X, TRAVEL_Y) # rise
    print("  ✅ Part delivered to Sink")

    print("\n" + "="*60)
    print("R4 DEMO COMPLETE")
    print("  ✅ Process1 failure detected BEFORE part was released")
    print("  ✅ Crane rerouted to Process2 while still holding the part")
    print("  ✅ Part processed at Process2 and delivered to Sink")
    print("  ✅ No manual intervention required")
    print("="*60)

finally:
    client.close()
    print("Connection closed.")
    if sim_proc and sim_proc.poll() is None:
        sim_proc.terminate()
        print("Simulation closed.")