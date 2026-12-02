"""What the model proposes, and the guardrails between the proposal and the simulation."""
import itertools
import json
import re
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional

from entities.ant import AntCaste
from mind.config import MindConfig
from mind.observation import CASTE_COSTS
from mind.params import PARAM_SPECS_BY_NAME


class ProposalStatus(str, Enum):
    PENDING = 'pending'
    APPROVED = 'approved'    # human approved; waiting for the main thread to apply it
    APPLIED = 'applied'
    REJECTED = 'rejected'
    SUPERSEDED = 'superseded'
    FAILED = 'failed'        # the model reply could not be used at all


_ids = itertools.count(1)


@dataclass
class Proposal:
    rationale: str = ''
    params: Dict[str, float] = field(default_factory=dict)
    spawn: List[Dict[str, Any]] = field(default_factory=list)
    # Human-readable notes about what the guardrails changed or dropped.
    adjustments: List[str] = field(default_factory=list)
    status: ProposalStatus = ProposalStatus.PENDING
    id: int = field(default_factory=lambda: next(_ids))
    created_at: float = field(default_factory=time.time)
    sim_time: float = 0.0
    raw_response: str = ''
    human_note: str = ''
    latency_s: float = 0.0
    observation: Optional[Dict[str, Any]] = None

    @property
    def is_noop(self) -> bool:
        return not self.params and not self.spawn

    def summary(self) -> str:
        parts = [f'{name}={value:g}' for name, value in self.params.items()]
        parts += [f"+{item['count']} {item['caste']}" for item in self.spawn]
        return ', '.join(parts) if parts else 'no change'

    def to_dict(self, include_observation: bool = False) -> Dict[str, Any]:
        data = asdict(self)
        data['status'] = self.status.value
        data['summary'] = self.summary()
        if not include_observation:
            data.pop('observation', None)
        return data


def extract_json_object(text: str) -> Dict[str, Any]:
    """Pull the first JSON object out of a reply. Local models like to wrap it in prose or fences."""
    text = text.strip()
    fenced = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = text.find('{')
    if start < 0:
        raise ValueError('reply contains no JSON object')
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(obj, dict):
        raise ValueError('reply JSON is not an object')
    return obj


def parse_proposal(text: str) -> Proposal:
    """Parse a model reply into an unguarded Proposal. Raises ValueError when unusable."""
    obj = extract_json_object(text)
    params = obj.get('params') or {}
    spawn = obj.get('spawn') or []
    if not isinstance(params, dict):
        raise ValueError('"params" must be an object')
    if isinstance(spawn, dict):
        spawn = [spawn]
    if not isinstance(spawn, list):
        raise ValueError('"spawn" must be a list')
    proposal = Proposal(rationale=str(obj.get('rationale', '')).strip(), raw_response=text)
    for name, value in params.items():
        try:
            proposal.params[str(name)] = float(value)
        except (TypeError, ValueError):
            proposal.adjustments.append(f'dropped {name}: value {value!r} is not a number')
    for item in spawn:
        if isinstance(item, dict):
            proposal.spawn.append(dict(item))
    return proposal


def apply_guardrails(proposal: Proposal, current_params: Mapping[str, float],
                     food_storage: float, config: MindConfig) -> Proposal:
    """Clamp a proposal in place to what the human allows. Returns the same proposal."""
    guarded: Dict[str, float] = {}
    for name, value in proposal.params.items():
        spec = PARAM_SPECS_BY_NAME.get(name)
        if spec is None:
            proposal.adjustments.append(f'dropped unknown parameter {name}')
            continue
        if name in config.locked_params:
            proposal.adjustments.append(f'dropped {name}: locked by operator')
            continue
        current = float(current_params.get(name, spec.default))
        max_step = (spec.max_val - spec.min_val) * config.max_step_fraction
        target = spec.clamp(value)
        if target != value:
            proposal.adjustments.append(f'{name}: {value:g} clamped to range -> {target:g}')
        limited = max(current - max_step, min(current + max_step, target))
        if limited != target:
            proposal.adjustments.append(f'{name}: step limited {target:g} -> {limited:g}')
        if abs(limited - current) > 1e-9:
            guarded[name] = round(limited, 4)
    proposal.params = guarded

    spawn_out: List[Dict[str, Any]] = []
    if proposal.spawn and not config.allow_spawn:
        proposal.adjustments.append('dropped spawn requests: spawning disabled by operator')
    elif proposal.spawn:
        budget_ants = config.max_spawn_per_decision
        budget_food = food_storage - config.spawn_food_reserve
        for item in proposal.spawn:
            caste_name = str(item.get('caste', '')).upper()
            try:
                caste = AntCaste[caste_name]
                count = int(item.get('count', 1))
            except (KeyError, TypeError, ValueError):
                proposal.adjustments.append(f'dropped spawn request {item!r}')
                continue
            cost = CASTE_COSTS[caste]
            affordable = int(max(0.0, budget_food) // cost)
            allowed = max(0, min(count, budget_ants, affordable))
            if allowed < count:
                proposal.adjustments.append(
                    f'spawn {caste_name}: {count} -> {allowed} (ant cap or food reserve)')
            if allowed > 0:
                spawn_out.append({'caste': caste_name, 'count': allowed})
                budget_ants -= allowed
                budget_food -= allowed * cost
    proposal.spawn = spawn_out
    return proposal
