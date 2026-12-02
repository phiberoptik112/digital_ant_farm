"""Human-tunable settings for the colony director."""
import json
import os
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional


class DirectorMode(str, Enum):
    OFF = 'off'          # never call the model
    SUGGEST = 'suggest'  # model proposes, a human approves or rejects
    AUTO = 'auto'        # proposals apply immediately, still clamped by the guardrails


DEFAULT_SYSTEM_PROMPT = """You are the collective instinct of a leafcutter ant colony in a simulation.
You do not steer individual ants. Every few seconds you receive a JSON snapshot of the colony and
you may retune colony-wide behavior parameters and request new ants from the queen.

Goals, in priority order:
1. Keep food_storage from running out (starvation kills ants).
2. Grow the population toward max_population while food allows.
3. Keep foragers on productive trails; let trails to exhausted food fade.

Rules:
- Only use parameter names listed in "parameters"; stay inside each [min, max].
- Prefer small, deliberate changes. Change nothing if the colony is doing well.
- Spawning costs food (see "castes"). Never spend food the colony needs to survive.
- Reply with ONE JSON object and nothing else:
  {"rationale": "<one or two sentences>",
   "params": {"<name>": <number>, ...},
   "spawn": [{"caste": "WORKER|SOLDIER|SCOUT|NURSE", "count": <int>}]}
"""


@dataclass
class MindConfig:
    mode: DirectorMode = DirectorMode.OFF
    # Any OpenAI-compatible chat completions server. Ollama: http://localhost:11434/v1
    # llama.cpp server: http://localhost:8080/v1   LM Studio: http://localhost:1234/v1
    base_url: str = 'http://localhost:11434/v1'
    model: str = 'llama3.1:8b'
    api_key: str = ''
    temperature: float = 0.4
    max_tokens: int = 400
    request_timeout_s: float = 60.0
    json_mode: bool = True
    # 'openai' talks to base_url. 'heuristic' is a built-in rule-based stand-in for offline runs.
    backend: str = 'openai'

    # Seconds of simulation time between decisions.
    interval_s: float = 10.0
    # Largest move per decision, as a fraction of a parameter's slider range.
    max_step_fraction: float = 0.15
    # Parameters the model may not touch.
    locked_params: List[str] = field(default_factory=list)
    allow_spawn: bool = True
    max_spawn_per_decision: int = 5
    # Food that spawning may never dip below.
    spawn_food_reserve: float = 30.0

    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    # Free-form guidance from the human, appended to every prompt.
    operator_notes: str = ''
    # How many past decisions (with human verdicts) are echoed back to the model.
    history_in_prompt: int = 4

    log_path: Optional[str] = 'mind_log.jsonl'
    control_port: int = 8765

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data['mode'] = self.mode.value
        data['api_key'] = '***' if self.api_key else ''
        return data

    def update(self, changes: Mapping[str, Any]) -> List[str]:
        """Apply known fields from ``changes``. Unknown keys are ignored; returns the keys applied."""
        known = {f.name: f for f in fields(self)}
        applied = []
        for key, value in changes.items():
            if key not in known:
                continue
            current = getattr(self, key)
            if key == 'mode':
                value = DirectorMode(value)
            elif isinstance(current, bool):
                value = bool(value)
            elif isinstance(current, int):
                value = int(value)
            elif isinstance(current, float):
                value = float(value)
            elif isinstance(current, list):
                value = list(value)
            setattr(self, key, value)
            applied.append(key)
        return applied


def load_config(path: Optional[str] = None) -> MindConfig:
    """Defaults, overridden by a JSON file, overridden by ANT_MIND_* environment variables."""
    config = MindConfig()
    path = path or os.environ.get('ANT_MIND_CONFIG', 'mind_config.json')
    if path and os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as handle:
            config.update(json.load(handle))
    env_map = {
        'ANT_MIND_MODE': 'mode',
        'ANT_MIND_BASE_URL': 'base_url',
        'ANT_MIND_MODEL': 'model',
        'ANT_MIND_API_KEY': 'api_key',
        'ANT_MIND_BACKEND': 'backend',
        'ANT_MIND_INTERVAL_S': 'interval_s',
        'ANT_MIND_PORT': 'control_port',
    }
    config.update({key: os.environ[env] for env, key in env_map.items() if env in os.environ})
    return config
