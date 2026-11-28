"""
agents/llm_planner.py
=====================
LLMPlannerAgent — R5: two LLM roles with provider switching.

Switch provider by setting LLM_PROVIDER in .env:
    LLM_PROVIDER=gemini   → uses Google Gemini (gemini-1.5-flash)
    LLM_PROVIDER=groq     → uses Groq (llama-3.3-70b-versatile)

Both providers auto-retry on rate limit errors.
Local fallback parser runs if both fail.

Role 1 — Order Interpreter (called once at startup)
    User types a natural language production order.
    LLM translates it into {"source1": N, "source2": M}.

Role 2 — Routing Decider (called each cycle)
    Receives live simulation state.
    Decides which source to pick from next, or wait.
"""

import json
import re
import time
import logging
import os

log = logging.getLogger("LLMPlannerAgent")

# ── Role 1: Order Interpreter prompt ──────────────────────────
ORDER_PROMPT = """
You are a production order interpreter for a crane manufacturing cell.

The cell has two sources:
  - Source1: produces Type-1 parts
  - Source2: produces Type-2 parts

The user will give you a natural language production order.
Extract how many parts from each source are needed.

Reply ONLY with a valid JSON object. No markdown, no explanation outside JSON.

Schema:
{
  "source1": <integer>,
  "source2": <integer>,
  "summary": "one sentence confirming what you understood"
}

Examples:
  "2 from source 1 and 1 from source 2"               -> {"source1": 2, "source2": 1, "summary": "Producing 2 Type-1 and 1 Type-2 part."}
  "make three type 1 and two type 2"                   -> {"source1": 3, "source2": 2, "summary": "Producing 3 Type-1 and 2 Type-2 parts."}
  "one of each"                                        -> {"source1": 1, "source2": 1, "summary": "Producing 1 of each type."}
  "just 2 type 2 parts"                                -> {"source1": 0, "source2": 2, "summary": "Producing 2 Type-2 parts only."}
  "source1 two and source2 one"                        -> {"source1": 2, "source2": 1, "summary": "Producing 2 Type-1 and 1 Type-2 parts."}
  "two quantity of part for source1 and one for source2" -> {"source1": 2, "source2": 1, "summary": "Producing 2 Type-1 and 1 Type-2 parts."}
"""

# ── Role 2: Routing Decider prompt ────────────────────────────
ROUTING_PROMPT = """
You are the routing agent in a decentralised crane control system.

Fixed routes:
  - Type-1 parts from Source1: Source1 -> Process1 -> Sink (vacuum=1)
  - Type-2 parts from Source2: Source2 -> Process2 -> Process1 -> Sink (vacuum=2)

Given the live simulation state, decide which source to pick from next.

Reply ONLY with a valid JSON object. No markdown, no explanation outside JSON.

Schema:
{
  "action":   "pick_and_route" or "wait",
  "source":   "source1" or "source2",
  "vac_mode": 1 or 2,
  "reason":   "one sentence"
}

Rules:
- source1 needs P1 to be clear.
- source2 needs both P2 AND P1 to be clear (uses both stations).
- If both sources have parts: prefer source1 if P1 is clear.
- If required stations are busy: action="wait".
- If no source has a part: action="wait".
"""

# ── word-to-number map ─────────────────────────────────────────
WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


class LLMPlannerAgent:

    def __init__(self, api_key: str, model: str = None):
        self.logger   = logging.getLogger("LLMPlannerAgent")
        self._provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
        self._api_key  = api_key

        if self._provider == "groq":
            from groq import Groq
            self._client = Groq(api_key=api_key)
            self._model  = model or "llama-3.3-70b-versatile"
            self.logger.info(f"Using Groq — model: {self._model}")
        else:
            from google import genai
            self._client = genai.Client(api_key=api_key)
            self._model  = model or "gemini-1.5-flash"
            self.logger.info(f"Using Gemini — model: {self._model}")

    # ── API call with auto-retry on rate limit ─────────────────
    def _call(self, prompt: str, max_retries: int = 2) -> str | None:
        """
        Returns response text on success.
        Returns None if all retries exhausted — callers go to fallback.
        """
        for attempt in range(max_retries + 1):
            try:
                if self._provider == "groq":
                    response = self._client.chat.completions.create(
                        model=self._model,
                        messages=[{"role": "user", "content": prompt}],
                        temperature=0.1,
                        max_tokens=256,
                    )
                    return response.choices[0].message.content.strip()
                else:
                    response = self._client.models.generate_content(
                        model=self._model,
                        contents=prompt,
                    )
                    return response.text.strip()

            except Exception as e:
                err_str = str(e)
                is_rate_limit = (
                    "429" in err_str
                    or "RESOURCE_EXHAUSTED" in err_str
                    or "rate_limit_exceeded" in err_str
                )
                if is_rate_limit:
                    match = re.search(r"(\d+)\s*(?:s|seconds?)", err_str, re.IGNORECASE)
                    wait  = int(match.group(1)) + 2 if match else 60
                    if attempt < max_retries:
                        self.logger.warning(
                            f"Rate limited — waiting {wait}s "
                            f"(attempt {attempt+1}/{max_retries})..."
                        )
                        print(f"\n  ⏳ {self._provider.upper()} rate limited — retrying in {wait}s...")
                        time.sleep(wait)
                    else:
                        self.logger.error(
                            f"Rate limit retries exhausted — switching to fallback"
                        )
                        print(f"\n  ❌ {self._provider.upper()} unavailable — using fallback")
                        return None   # signal to caller to use fallback
                else:
                    self.logger.error(f"LLM error: {e}")
                    return None   # non-rate-limit error — also go to fallback

    def _strip_fences(self, raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.replace("```json", "").replace("```", "")
        return raw.strip()

    # ── fallback order parser ──────────────────────────────────
    def _fallback_parse(self, text: str) -> dict:
        """
        Local parser when LLM is unavailable.
        Splits on 'and', detects source keyword per clause,
        strips the source keyword before extracting quantity
        so 'source1' digit doesn't get picked up as the count.
        """
        text = text.lower()
        for word, val in WORD_NUMBERS.items():
            text = re.sub(rf"\b{word}\b", str(val), text)

        if re.search(r"\b(?:1|one)\s+of\s+each\b", text):
            self.logger.info("Fallback: one of each")
            return {"source1": 1, "source2": 1,
                    "summary": "Fallback parser: producing 1 of each type."}

        source1, source2 = 0, 0
        clauses = re.split(r"\band\b", text)
        for clause in clauses:
            clause = clause.strip()
            is_s1  = bool(re.search(r"source\s*1\b|source1\b|type\s*1\b|type1\b", clause))
            is_s2  = bool(re.search(r"source\s*2\b|source2\b|type\s*2\b|type2\b", clause))
            stripped   = re.sub(r"source\s*\d|type\s*\d", "", clause).strip()
            num_match  = re.search(r"\d+", stripped)
            if not num_match:
                continue
            num = int(num_match.group())
            if is_s1:
                source1 = num
            elif is_s2:
                source2 = num

        self.logger.info(f"Fallback result: source1={source1} source2={source2}")
        return {
            "source1": source1,
            "source2": source2,
            "summary": f"Fallback parser: producing {source1} Type-1 and {source2} Type-2 parts."
        }

    # ── fallback routing ───────────────────────────────────────
    def _fallback_route(self, state: dict) -> dict:
        s1       = state.get("source1", 0) == 1
        s2       = state.get("source2", 0) == 1
        p1_clear = state["P1"]["is_clear"]
        p2_clear = state["P2"]["is_clear"]
        if s1 and p1_clear:
            return {"action": "pick_and_route", "source": "source1",
                    "vac_mode": 1, "reason": "Fallback: Source1 available, P1 clear."}
        if s2 and p1_clear and p2_clear:
            return {"action": "pick_and_route", "source": "source2",
                    "vac_mode": 2, "reason": "Fallback: Source2 available, P1 and P2 clear."}
        return {"action": "wait", "source": "source1",
                "vac_mode": 1, "reason": "Fallback: waiting for clear station."}

    # ── Role 1: interpret user order ───────────────────────────
    def interpret_order(self, user_input: str) -> dict:
        self.logger.info(f"Interpreting order: '{user_input}'")
        prompt = f"{ORDER_PROMPT}\n\nUser input:\n{user_input}"
        raw = self._call(prompt)
        if raw is None:
            self.logger.warning("LLM unavailable — using fallback parser")
            return self._fallback_parse(user_input)
        try:
            self.logger.info(f"Order raw: {raw}")
            return json.loads(self._strip_fences(raw))
        except json.JSONDecodeError as e:
            self.logger.error(f"JSON parse error: {e} — using fallback parser")
            return self._fallback_parse(user_input)

    # ── Role 2: routing decision ───────────────────────────────
    def decide(self, state: dict) -> dict:
        user_msg = f"Current simulation state:\n{json.dumps(state, indent=2)}"
        self.logger.info(f"Querying LLM | state={state}")
        prompt = f"{ROUTING_PROMPT}\n\nUser input:\n{user_msg}"
        raw = self._call(prompt)
        if raw is None:
            self.logger.warning("LLM unavailable — using fallback routing")
            return self._fallback_route(state)
        try:
            self.logger.info(f"LLM routing raw: {raw}")
            decision = json.loads(self._strip_fences(raw))
            self.logger.info(f"LLM decision: {decision}")
            return decision
        except json.JSONDecodeError as e:
            self.logger.error(f"JSON parse error: {e} — using fallback routing")
            return self._fallback_route(state)