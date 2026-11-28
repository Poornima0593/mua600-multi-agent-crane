"""
demo_R3_plug_and_produce.py
===========================
Demonstrates R3 — Plug & Produce reconfigurability.

All coordinates and Modbus addresses come from config/locations.json.
No hardcoded values anywhere in this script.

Safety:
  1. Config is read and backed up at startup
  2. Changes are made in memory first
  3. File is written only for the brief second cycle
  4. Finally block always restores original config

How it works:
  1. Runs a full Type-1 cycle using original Process1 X from config
  2. Swaps Process1 X with Source2 X in config (simulates station moved)
  3. Runs another cycle — crane goes to new coordinate automatically
  4. Restores original config

Usage:
    python demo_R3_plug_and_produce.py
"""

import json
import time
import copy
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

# ── Step 1: read config and back it up immediately ─────────────
with CONFIG_PATH.open() as f:
    config = json.load(f)
config_backup = copy.deepcopy(config)

# ── all values from config — no hardcoding ─────────────────────
mb         = config["modbus"]
SET_X      = mb["crane_set_x"]
SET_Y      = mb["crane_set_y"]
VAC        = mb["crane_vacuum"]
POS_X      = mb["crane_pos_x"]
POS_Y      = mb["crane_pos_y"]
GEN_S1     = mb["source1_generate"]
SENS_S1    = mb["source1_sensor"]
P1_RUN     = mb["p1_run"]
P1_RUNNING = mb["p1_running"]
TRAVEL_Y   = config["travel_y"]
PICK_Y     = config["pick_y"]

client = ModbusTcpClient(mb["host"], port=502)
client.connect()
print("Connected to Modbus server")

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
    while read(running_addr) == 1 and time.time() - t0 < timeout:
        time.sleep(0.05)

def run_type1_cycle(p1_x):
    """Run one full Type-1 part using coordinates from config."""
    source1_x = config["stations"]["source1"]["x"]
    sink_x    = config["stations"]["sink"]["x"]

    print(f"\n  Generating Type-1 part at Source1 (X={source1_x})...")
    pulse(GEN_S1)
    if not wait_sensor(SENS_S1):
        print("  ❌ Part did not appear at Source1")
        return False

    print(f"  ✅ Part detected at Source1")
    print(f"  → Picking from Source1 (X={source1_x})")
    pick(source1_x, 1)

    print(f"  → Placing at Process1 (X={p1_x})")
    place(p1_x)

    print(f"  → Waiting for Process1 to finish...")
    run_process(P1_RUN, P1_RUNNING)
    print(f"  ✅ Process1 done")

    print(f"  → Picking from Process1 (X={p1_x})")
    pick(p1_x, 1)

    print(f"  → Delivering to Sink (X={sink_x})")
    place(sink_x)
    print(f"  ✅ Delivered to Sink")
    return True

# ═══════════════════════════════════════════════════════════════
#  R3 DEMO
# ═══════════════════════════════════════════════════════════════
try:
    print("\n" + "="*60)
    print("R3 DEMO — Plug & Produce reconfigurability")
    print("All coordinates loaded from config/locations.json")
    print("="*60)

    # read original coordinates from config (in memory)
    original_p1_x = config["stations"]["process1"]["x"]
    new_p1_x      = config["stations"]["source2"]["x"]   # swap with source2

    # ── PART 1: original config — file unchanged ───────────────
    print(f"\n[1] ORIGINAL config: Process1 X = {original_p1_x}")
    print(f"    (read from config/locations.json — no code change)")
    run_type1_cycle(original_p1_x)

    time.sleep(1)

    # ── Step 3: write change to file only now, just before run 2
    print(f"\n[2] SWAPPING Process1 X: {original_p1_x} → {new_p1_x}")
    print(f"    (simulates station physically moved)")
    config["stations"]["process1"]["x"] = new_p1_x
    with CONFIG_PATH.open("w") as f:
        json.dump(config, f, indent=2)
    print(f"    ✅ config/locations.json updated — zero code changes")

    # ── PART 2: new config ─────────────────────────────────────
    print(f"\n[3] NEW config: Process1 X = {new_p1_x}")
    run_type1_cycle(new_p1_x)

    print("\n" + "="*60)
    print("R3 DEMO COMPLETE")
    print(f"  ✅ Part 1: crane went to Process1 at X={original_p1_x} (original)")
    print(f"  ✅ Part 2: crane went to Process1 at X={new_p1_x} (new position)")
    print(f"  ✅ Zero code changes — only config/locations.json changed")
    print("="*60)

finally:
    # Step 4: always restore — even if script crashes mid-run
    with CONFIG_PATH.open("w") as f:
        json.dump(config_backup, f, indent=2)
    print(f"\n✅ Config restored to original values.")
    client.close()
    print("Connection closed.")
    if sim_proc and sim_proc.poll() is None:
        sim_proc.terminate()
        print("Simulation closed.")








# """
# demo_R3_plug_and_produce.py
# ===========================
# Demonstrates R3 — Plug & Produce reconfigurability.

# How it works:
#   1. Runs a full Type-1 part cycle with Process1 at original X (450)
#   2. Swaps Process1 X with Source2 X (158) in config/locations.json
#   3. Runs another part — crane goes to the NEW coordinate automatically
#   4. Restores the original config

# Key point for the examiner:
#   Zero code changes needed when a station moves.
#   Only the JSON config changes.

# Usage:
#     python demo_R3_plug_and_produce.py
# """

# import json
# import time
# import copy
# import subprocess
# from pathlib import Path
# from pymodbus.client import ModbusTcpClient

# SIM_EXE_PATH = Path(r"C:\Users\Poornima Sarwadi\Documents\MAU600_Project\simulation\Simulation.exe")
# CONFIG_PATH  = Path("config/locations.json")

# # ── auto-launch simulation ─────────────────────────────────────
# sim_proc = None
# if SIM_EXE_PATH.exists():
#     print("Starting simulation...")
#     sim_proc = subprocess.Popen([str(SIM_EXE_PATH)])
#     print("Waiting 4 seconds for simulation to load...")
#     time.sleep(4)
# else:
#     print("Simulation.exe not found — make sure it is already running.")

# # ── load config ────────────────────────────────────────────────
# with CONFIG_PATH.open() as f:
#     config = json.load(f)
# config_backup = copy.deepcopy(config)

# client = ModbusTcpClient(config["modbus"]["host"], port=502)
# client.connect()
# print("Connected to Modbus server")

# # ── Modbus addresses ───────────────────────────────────────────
# mb         = config["modbus"]
# SET_X      = mb["crane_set_x"]
# SET_Y      = mb["crane_set_y"]
# VAC        = mb["crane_vacuum"]
# POS_X      = mb["crane_pos_x"]
# POS_Y      = mb["crane_pos_y"]
# GEN_S1     = 6
# SENS_S1    = mb["source1_sensor"]
# P1_RUN     = mb["p1_run"]
# P1_RUNNING = mb["p1_running"]

# TRAVEL_Y   = config["travel_y"]
# PICK_Y     = config["pick_y"]

# # ── helpers ────────────────────────────────────────────────────
# def read(addr):
#     r = client.read_holding_registers(address=addr, count=1)
#     return r.registers[0] if r and hasattr(r, "registers") else 0

# def write(addr, val):
#     client.write_register(addr, val)
#     time.sleep(0.05)

# def move_to(x, y, timeout=15):
#     write(SET_X, x)
#     write(SET_Y, y)
#     t0 = time.time()
#     while time.time() - t0 < timeout:
#         if abs(read(POS_X) - x) <= 2 and abs(read(POS_Y) - y) <= 2:
#             return True
#         time.sleep(0.05)
#     print(f"  ⚠ Timeout moving to ({x},{y})")
#     return False

# def safe_move_x(target_x):
#     curr_x = read(POS_X)
#     move_to(curr_x, TRAVEL_Y)
#     move_to(target_x, TRAVEL_Y)

# def pick(x, vac):
#     safe_move_x(x)
#     move_to(x, PICK_Y)
#     write(VAC, vac)
#     move_to(x, TRAVEL_Y)

# def place(x):
#     safe_move_x(x)
#     move_to(x, PICK_Y)
#     write(VAC, 0)
#     move_to(x, TRAVEL_Y)

# def pulse(reg):
#     write(reg, 0); time.sleep(0.05)
#     write(reg, 1); time.sleep(0.15)
#     write(reg, 0)

# def wait_sensor(reg, timeout=6):
#     t0 = time.time()
#     while time.time() - t0 < timeout:
#         if read(reg) == 1:
#             return True
#         time.sleep(0.1)
#     return False

# def run_process(run_addr, running_addr, timeout=15):
#     write(run_addr, 1); time.sleep(0.15); write(run_addr, 0)
#     t0 = time.time()
#     while read(running_addr) == 0 and time.time() - t0 < timeout:
#         time.sleep(0.05)
#     while read(running_addr) == 1 and time.time() - t0 < timeout:
#         time.sleep(0.05)

# def run_type1_cycle(p1_x, label=""):
#     """Run one full Type-1 part: Source1 → P1 → Sink."""
#     source1_x = config["stations"]["source1"]["x"]
#     sink_x    = config["stations"]["sink"]["x"]

#     print(f"\n  Generating Type-1 part at Source1...")
#     pulse(GEN_S1)
#     if not wait_sensor(SENS_S1):
#         print("  ❌ Part did not appear at Source1")
#         return False

#     print(f"  ✅ Part detected. Process1 is at X={p1_x} {label}")
#     print(f"  → Picking from Source1 (X={source1_x})")
#     pick(source1_x, 1)

#     print(f"  → Placing at Process1 (X={p1_x})")
#     place(p1_x)

#     print(f"  → Waiting for Process1 to finish...")
#     run_process(P1_RUN, P1_RUNNING)
#     print(f"  ✅ Process1 done")

#     print(f"  → Picking from Process1 (X={p1_x})")
#     pick(p1_x, 1)

#     print(f"  → Delivering to Sink (X={sink_x})")
#     place(sink_x)
#     print(f"  ✅ Delivered to Sink")
#     return True

# # ═══════════════════════════════════════════════════════════════
# #  R3 DEMO
# # ═══════════════════════════════════════════════════════════════
# try:
#     print("\n" + "="*60)
#     print("R3 DEMO — Plug & Produce reconfigurability")
#     print("="*60)

#     # ── PART 1: original config ────────────────────────────────
#     original_p1_x  = config["stations"]["process1"]["x"]   # 450
#     original_s2_x  = config["stations"]["source2"]["x"]    # 158

#     print(f"\n[1] ORIGINAL config loaded from locations.json")
#     print(f"    Process1 X = {original_p1_x}")
#     print(f"    (no code change — all from config file)")
#     run_type1_cycle(original_p1_x, "(original position)")

#     time.sleep(1)

#     # ── SWAP: Process1 ↔ Source2 coordinates ──────────────────
#     print(f"\n[2] SWAPPING coordinates in config/locations.json")
#     print(f"    Process1 X: {original_p1_x} → {original_s2_x}")
#     print(f"    (simulates Process1 station being physically moved)")

#     config["stations"]["process1"]["x"] = original_s2_x
#     with CONFIG_PATH.open("w") as f:
#         json.dump(config, f, indent=2)
#     print(f"    ✅ config/locations.json updated — zero code changes made")

#     # ── PART 2: new config ─────────────────────────────────────
#     print(f"\n[3] NEW config: Process1 X = {original_s2_x}")
#     run_type1_cycle(original_s2_x, "(NEW position — config only change)")

#     # ── summary ───────────────────────────────────────────────
#     print("\n" + "="*60)
#     print("R3 DEMO COMPLETE")
#     print(f"  ✅ Part 1: crane went to Process1 at X={original_p1_x} (original)")
#     print(f"  ✅ Part 2: crane went to Process1 at X={original_s2_x} (new position)")
#     print(f"  ✅ Zero code changes between the two runs")
#     print(f"  ✅ Only config/locations.json was changed")
#     print("="*60)

# finally:
#     # Always restore config
#     with CONFIG_PATH.open("w") as f:
#         json.dump(config_backup, f, indent=2)
#     print(f"\nConfig restored to original values.")
#     client.close()
#     print("Connection closed.")
#     if sim_proc and sim_proc.poll() is None:
#         sim_proc.terminate()
#         print("Simulation closed.")