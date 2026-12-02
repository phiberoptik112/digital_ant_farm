"""Colony director: asks a model for colony-level decisions at a slow cadence.

The model never runs per ant or per frame. ``tick`` is cheap and called every frame; at most one
request is in flight, on a worker thread. Simulation state is only read or written on the main
thread (``tick`` builds the observation, ``apply_ready`` mutates the sim).
"""
import json
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Protocol

from entities.ant import AntCaste
from mind.config import DirectorMode, MindConfig
from mind.llm_client import DecisionBackend, LLMError, make_backend
from mind.proposal import Proposal, ProposalStatus, apply_guardrails, parse_proposal

HISTORY_LIMIT = 100


class ParamSink(Protocol):
    def apply_params(self, params: Mapping[str, float]) -> Dict[str, float]: ...


class ColonyDirector:
    def __init__(self, config: MindConfig, backend: Optional[DecisionBackend] = None):
        self.config = config
        self._backend = backend
        self._backend_key = None
        self._lock = threading.RLock()
        self._history: Deque[Proposal] = deque(maxlen=HISTORY_LIMIT)
        self._in_flight = False
        self._force_next = False
        self._last_request_sim_time: Optional[float] = None
        self.last_error = ''
        self.last_latency_s = 0.0

    # ---- main thread -------------------------------------------------------------------------

    def tick(self, sim_time: float, observe: Callable[[], Dict[str, Any]]) -> bool:
        """Start a decision if one is due. Returns True when a request was started."""
        with self._lock:
            if self.config.mode == DirectorMode.OFF and not self._force_next:
                return False
            if self._in_flight or self.pending() is not None:
                return False
            due = (self._last_request_sim_time is None
                   or sim_time - self._last_request_sim_time >= self.config.interval_s)
            if not (due or self._force_next):
                return False
            self._force_next = False
            self._in_flight = True
            self._last_request_sim_time = sim_time
        observation = observe()
        threading.Thread(target=self._decide, args=(observation, sim_time),
                         name='colony-director', daemon=True).start()
        return True

    def apply_ready(self, params: ParamSink, colony) -> List[Proposal]:
        """Apply every approved proposal to the simulation. Call once per frame on the main thread."""
        with self._lock:
            ready = [p for p in self._history if p.status == ProposalStatus.APPROVED]
        for proposal in ready:
            applied_params = params.apply_params(proposal.params) if proposal.params else {}
            spawned = []
            for item in proposal.spawn:
                caste = AntCaste[item['caste']]
                if colony.can_spawn_caste(caste, item['count']):
                    ants = colony.spawn_multiple_ants(caste, item['count'])
                    spawned.append({'caste': item['caste'], 'count': len(ants)})
                else:
                    proposal.adjustments.append(f"spawn {item['caste']} x{item['count']} refused by colony")
            with self._lock:
                proposal.params = applied_params
                proposal.spawn = spawned
                proposal.status = ProposalStatus.APPLIED
            self._log('applied', proposal)
        return ready

    # ---- human controls (any thread) -----------------------------------------------------------

    def pending(self) -> Optional[Proposal]:
        with self._lock:
            for proposal in reversed(self._history):
                if proposal.status == ProposalStatus.PENDING:
                    return proposal
        return None

    def approve(self, proposal_id: Optional[int] = None, edited_params: Optional[Mapping[str, float]] = None,
                note: str = '') -> Proposal:
        """Approve a pending proposal. ``edited_params`` replaces the model's parameter changes."""
        with self._lock:
            proposal = self._find_pending(proposal_id)
            if edited_params is not None:
                proposal.params = {str(k): float(v) for k, v in edited_params.items()}
                proposal.adjustments.append('parameters edited by operator')
            proposal.status = ProposalStatus.APPROVED
            proposal.human_note = note
        self._log('approved', proposal)
        return proposal

    def reject(self, proposal_id: Optional[int] = None, note: str = '') -> Proposal:
        with self._lock:
            proposal = self._find_pending(proposal_id)
            proposal.status = ProposalStatus.REJECTED
            proposal.human_note = note
        self._log('rejected', proposal)
        return proposal

    def request_now(self) -> None:
        """Ask for a decision on the next tick, even if the interval has not elapsed or mode is off."""
        with self._lock:
            self._force_next = True

    def set_mode(self, mode: DirectorMode) -> None:
        with self._lock:
            self.config.mode = mode
            if mode == DirectorMode.OFF:
                pending = self.pending()
                if pending is not None:
                    pending.status = ProposalStatus.SUPERSEDED

    def cycle_mode(self) -> DirectorMode:
        order = [DirectorMode.OFF, DirectorMode.SUGGEST, DirectorMode.AUTO]
        self.set_mode(order[(order.index(self.config.mode) + 1) % len(order)])
        return self.config.mode

    def update_config(self, changes: Mapping[str, Any]) -> List[str]:
        with self._lock:
            mode = changes.get('mode')
            applied = self.config.update({k: v for k, v in changes.items() if k != 'mode'})
            if mode is not None:
                self.set_mode(DirectorMode(mode))
                applied.append('mode')
            return applied

    def history(self, limit: int = 20) -> List[Proposal]:
        with self._lock:
            return list(self._history)[-limit:]

    def get(self, proposal_id: int) -> Optional[Proposal]:
        with self._lock:
            return next((p for p in self._history if p.id == proposal_id), None)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            pending = self.pending()
            return {
                'mode': self.config.mode.value,
                'backend': self.config.backend,
                'model': self.config.model,
                'in_flight': self._in_flight,
                'pending': pending.to_dict() if pending else None,
                'last_error': self.last_error,
                'last_latency_s': round(self.last_latency_s, 2),
                'decisions': len(self._history),
            }

    # ---- worker thread -----------------------------------------------------------------------

    def build_messages(self, observation: Dict[str, Any]) -> List[Dict[str, str]]:
        with self._lock:
            config = self.config
            past = [p for p in self._history if p.status != ProposalStatus.PENDING]
            past = past[-config.history_in_prompt:] if config.history_in_prompt > 0 else []
        system = config.system_prompt.strip()
        if config.operator_notes.strip():
            system += '\n\nGuidance from the human operator (follow it):\n' + config.operator_notes.strip()
        if config.locked_params:
            system += '\n\nLocked parameters (do not change): ' + ', '.join(config.locked_params)
        if past:
            lines = []
            for p in past:
                verdict = p.status.value + (f' - operator said: "{p.human_note}"' if p.human_note else '')
                lines.append(f'- t={p.sim_time:.0f}s you proposed [{p.summary()}] '
                             f'because "{p.rationale}" -> {verdict}')
            system += '\n\nYour recent decisions and how they were received:\n' + '\n'.join(lines)
        return [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': 'Colony snapshot:\n' + json.dumps(observation, separators=(',', ':'))},
        ]

    def _get_backend(self) -> DecisionBackend:
        key = self.config.backend
        if self._backend is None or (self._backend_key is not None and self._backend_key != key):
            self._backend = make_backend(self.config)
            self._backend_key = key
        return self._backend

    def _decide(self, observation: Dict[str, Any], sim_time: float) -> None:
        started = time.monotonic()
        raw = ''
        try:
            raw = self._get_backend().complete(self.build_messages(observation), self.config)
            proposal = parse_proposal(raw)
            current = {name: p['value'] for name, p in observation['parameters'].items()}
            apply_guardrails(proposal, current, observation['colony']['food_storage'], self.config)
            error = ''
        except (LLMError, ValueError) as exc:
            proposal = Proposal(status=ProposalStatus.FAILED, raw_response=raw, rationale=str(exc))
            error = str(exc)
        proposal.sim_time = sim_time
        proposal.latency_s = time.monotonic() - started
        proposal.observation = observation
        with self._lock:
            if proposal.status != ProposalStatus.FAILED:
                if proposal.is_noop:
                    proposal.status = ProposalStatus.APPLIED
                elif self.config.mode == DirectorMode.AUTO:
                    proposal.status = ProposalStatus.APPROVED
            self._history.append(proposal)
            self._in_flight = False
            self.last_error = error
            self.last_latency_s = proposal.latency_s
        self._log('decided', proposal)

    # ---- helpers -----------------------------------------------------------------------------

    def _find_pending(self, proposal_id: Optional[int]) -> Proposal:
        if proposal_id is None:
            proposal = self.pending()
        else:
            proposal = self.get(proposal_id)
        if proposal is None or proposal.status != ProposalStatus.PENDING:
            raise KeyError(f'no pending proposal {proposal_id if proposal_id is not None else ""}'.strip())
        return proposal

    def _log(self, event: str, proposal: Proposal) -> None:
        path = self.config.log_path
        if not path:
            return
        record = {'event': event, 'time': time.time(),
                  **proposal.to_dict(include_observation=(event == 'decided'))}
        try:
            with open(path, 'a', encoding='utf-8') as handle:
                handle.write(json.dumps(record) + '\n')
        except OSError:
            pass
