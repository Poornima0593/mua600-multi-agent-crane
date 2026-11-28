# Decentralized Multi-Agent Crane Control with an LLM Planner

A multi-agent system that runs a simulated manufacturing cell: two sources, two process stations, a sink and one crane, with no central control script. You type a production order in plain English, a large language model (LLM) interprets it and decides the routing, and six autonomous agents carry it out over **Modbus TCP**.

Course project in MUA600 Multi-Agent Systems, M.Sc. AI and Automation, University West, Sweden. It implements all five requirement levels, R1–R5, which together are the requirements for grade A.

```
  Your order: 2 parts from source 1 and 1 from source 2

  🤖 Sending order to LLM for interpretation...
  ✅ LLM understood: <the LLM's summary of the order>
     Source1 (Type-1): 2 parts
     Source2 (Type-2): 1 parts
```

## Requirements covered

| Level | Requirement | How it is solved |
|-------|-------------|------------------|
| R1 | Decentralized control | Six agents, each owning only its own Modbus registers; no global state |
| R2 | Multiple product types | Type-1: Source1 → Process1 → Sink. Type-2: Source2 → Process2 → Process1 → Sink |
| R3 | Plug & Produce | All coordinates and addresses live in `config/locations.json`; move a station and the crane follows with no code change |
| R4 | Failure recovery | If a station fails, the part agent reroutes to the alternative station while the crane still holds the part |
| R5 | LLM planner | Natural-language orders and per-cycle routing decisions by an LLM that never touches Modbus |

## The agents

| Agent | Responsibility |
|-------|----------------|
| `CraneAgent` | The only agent that writes crane position and vacuum. Handles all movement and collision avoidance: it always lifts to travel height (Y = 200) before moving in X. |
| `SourceAgent` | Reads the source sensors and reports when a part is present. Read-only. |
| `ProcessAgent` (×2) | Owns one process station: starts it, monitors it and reports when it is done. |
| `SinkAgent` | Records delivered parts. No Modbus writes. |
| `PartAgent` | Owns one part's route as an ordered list of steps, and reroutes it around a failed station (R4). |
| `LLMPlannerAgent` | Interprets the order and chooses the next part to route, with a one-sentence reason. Uses Groq (Llama 3.3 70B) with Google Gemini as a fallback. Has no Modbus access. |

Adding a third process station means adding one more `ProcessAgent` instance and one config entry. In a centralized script, every condition would have to change.

## Example log

Every event is written to `crane_log.csv`, including the LLM's reason for each decision:

```csv
product_id,timestamp,x,y,vacuum,event,llm_reason
SOURCE1-1,2026-06-08T07:45:56,55,200,1,picked_from_source,Source1 has a part and Process1 is clear
SOURCE1-1,2026-06-08T07:46:01,450,200,0,placed_at_P1,Source1 has a part and Process1 is clear
SOURCE1-1,2026-06-08T07:46:13,945,200,0,delivered_to_sink,Source1 has a part and Process1 is clear
SOURCE2-1,2026-06-08T07:46:22,158,200,2,picked_from_source,Source2 has a part and both required stations P1 and P2 are clear
SOURCE2-1,2026-06-08T07:46:28,650,200,0,placed_at_P2,Source2 has a part and both required stations P1 and P2 are clear
```

## Project structure

```
├── agents/
│   ├── crane_agent.py           crane Modbus I/O, pick/place, collision avoidance
│   ├── source_agent.py          source sensors, part presence
│   ├── process_agent.py         one process station (used for P1 and P2)
│   ├── sink_agent.py            delivered parts
│   ├── part_agent.py            route plan per part, rerouting (R4)
│   └── llm_planner.py           order interpretation and routing (R5)
├── config/locations.json        all coordinates and Modbus addresses (R3)
├── modbus/modbus_client.py      shared Modbus TCP wrapper (pymodbus)
├── main.py                      orchestrator and entry point (R1–R5)
├── demo_R3_plug_and_produce.py  standalone Plug & Produce demo
├── demo_R4_failure_recovery.py  standalone failure-recovery demo
└── .env.example                 template for API keys and simulator path
```

## Setup

Python 3.11 or higher.

```bash
pip install -r requirements.txt
copy .env.example .env      # Windows (use cp on macOS/Linux)
```

Open `.env` and fill in:
- your Groq API key (free at [console.groq.com](https://console.groq.com)),
- optionally your Gemini key (free at [aistudio.google.com](https://aistudio.google.com/apikey)),
- the path to the simulator executable.

Never commit `.env`; it is listed in `.gitignore`.

## Running

```bash
python main.py                        # full system: type an order, production runs automatically
python demo_R3_plug_and_produce.py    # moves Process1 in the config; the crane follows with no code change
python demo_R4_failure_recovery.py    # a station fails mid-route; the part is rerouted to Process2
```

The simulator starts automatically if its path is set; otherwise start it first. Example orders: `one of each`, `2 parts from source 1 and 1 from source 2`, `make three type 1 and two type 2`.

If one LLM provider hits its daily free quota, switch to the other by changing `LLM_PROVIDER` in `.env` (`groq` or `gemini`).

## Modbus address reference

| Resource | Signal | Address | Direction |
|---|---|---|---|
| Crane | setX / setY / vacuum | 1 / 2 / 3 | Write |
| Crane | posX / posY | 15 / 16 | Read |
| Process1 | run / isRunning / sensor | 4 / 19 / 21 | Write / Read / Read |
| Process2 | run / isRunning / sensor | 5 / 20 / 22 | Write / Read / Read |
| Source1 | sensor / generate | 17 / 6 | Read / Write |
| Source2 | sensor / generate | 18 / 7 | Read / Write |

## Design notes

- **Why a hybrid Python design:** custom agents keep the Modbus control loop deterministic, while the LLM adds flexibility only where it helps: understanding orders and choosing routes. Frameworks such as JADE, AgentPy and AutoGen were compared; each lacked either Python LLM integration, industrial I/O, or predictable timing.
- **Safety:** the crane always lifts to travel height before moving sideways. A real cell would still need PLC interlocks, because the LLM's output is probabilistic.
- **Data:** cell state is sent to an external LLM API. An industrial deployment should run the planner locally.

## Tech stack

Python · multi-agent systems · pymodbus (Modbus TCP) · Groq API (Llama 3.3 70B) · Google Gemini · python-dotenv
