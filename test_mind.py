#!/usr/bin/env python3
"""Tests for the colony director: parsing, guardrails, HITL flow, LLM HTTP client, control API."""
import json
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.append('src')

from entities.ant import AntCaste
from entities.colony import Colony
from entities.food import FoodManager
from entities.pheromone import PheromoneManager
from mind.config import DirectorMode, MindConfig
from mind.control_server import ControlServer
from mind.director import ColonyDirector
from mind.llm_client import OpenAICompatibleClient
from mind.observation import build_observation
from mind.params import default_params
from mind.proposal import ProposalStatus, apply_guardrails, parse_proposal


class ParamStore:
    def __init__(self):
        self.params = default_params()

    def apply_params(self, params):
        self.params.update(params)
        return dict(params)


class ScriptedBackend:
    def __init__(self, reply):
        self.reply = reply
        self.messages = None

    def complete(self, messages, config):
        self.messages = messages
        return self.reply


def make_world():
    pheromones = PheromoneManager(world_bounds=(0, 0, 800, 600))
    food = FoodManager(world_bounds=(0, 0, 800, 600))
    colony = Colony(position=(400, 300), max_population=50)
    colony.set_pheromone_manager(pheromones)
    colony.receive_food(100.0)
    food.generate_patches(colony.position)
    return colony, food, pheromones


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_parse_tolerates_prose_and_fences():
    reply = 'Sure!\n```json\n{"rationale": "low food", "params": {"food_trail_strength": "1.5"}, ' \
            '"spawn": {"caste": "worker", "count": 2}}\n```\nHope that helps.'
    proposal = parse_proposal(reply)
    assert proposal.rationale == 'low food'
    assert proposal.params == {'food_trail_strength': 1.5}
    assert proposal.spawn == [{'caste': 'worker', 'count': 2}]


def test_guardrails_clamp_step_lock_and_spawn_budget():
    config = MindConfig(max_step_fraction=0.1, locked_params=['diffusion_rate'],
                        max_spawn_per_decision=3, spawn_food_reserve=30.0)
    proposal = parse_proposal(json.dumps({
        'rationale': 'x',
        'params': {'food_trail_strength': 99, 'diffusion_rate': 10, 'bogus': 1, 'ant_turn_speed': 3.0},
        'spawn': [{'caste': 'WORKER', 'count': 10}, {'caste': 'QUEEN', 'count': 1}],
    }))
    apply_guardrails(proposal, default_params(), food_storage=60.0, config=config)
    # food_trail_strength range is 0.05..5.0 -> max step 0.495 from the default 1.0
    assert abs(proposal.params['food_trail_strength'] - 1.495) < 1e-6
    assert 'diffusion_rate' not in proposal.params
    assert 'bogus' not in proposal.params
    assert 'ant_turn_speed' not in proposal.params  # unchanged values are dropped
    # (60 - 30 reserve) // 10 = 3 workers, also the per-decision cap
    assert proposal.spawn == [{'caste': 'WORKER', 'count': 3}]
    assert any('locked' in note for note in proposal.adjustments)


def test_observation_is_json_safe():
    colony, food, pheromones = make_world()
    observation = build_observation(colony, food, pheromones, default_params(), 12.0)
    json.dumps(observation)
    assert observation['colony']['food_storage'] > 0
    assert 'food_trail_strength' in observation['parameters']


def test_suggest_mode_waits_for_human_then_applies():
    colony, food, pheromones = make_world()
    reply = json.dumps({'rationale': 'more recruitment', 'params': {'food_trail_strength': 1.2},
                        'spawn': [{'caste': 'WORKER', 'count': 1}]})
    backend = ScriptedBackend(reply)
    director = ColonyDirector(MindConfig(mode=DirectorMode.SUGGEST, log_path=None), backend=backend)
    store = ParamStore()
    observe = lambda: build_observation(colony, food, pheromones, store.params, 0.0)

    assert director.tick(0.0, observe)
    assert wait_for(lambda: director.pending() is not None)
    assert director.apply_ready(store, colony) == []          # nothing applies before approval
    assert not director.tick(100.0, observe)                  # no new request while one is pending

    population = colony.population
    director.approve(note='ok')
    applied = director.apply_ready(store, colony)
    assert len(applied) == 1 and applied[0].status == ProposalStatus.APPLIED
    assert store.params['food_trail_strength'] == 1.2
    assert colony.get_caste_population(AntCaste.WORKER) >= 1 and colony.population == population + 1


def test_auto_mode_applies_and_rejection_feedback_reaches_prompt():
    colony, food, pheromones = make_world()
    backend = ScriptedBackend(json.dumps({'rationale': 'speed up', 'params': {'ant_max_velocity': 2.3}}))
    director = ColonyDirector(MindConfig(mode=DirectorMode.SUGGEST, log_path=None,
                                         operator_notes='Prefer scouts.'), backend=backend)
    store = ParamStore()
    observe = lambda: build_observation(colony, food, pheromones, store.params, 0.0)

    director.tick(0.0, observe)
    wait_for(lambda: director.pending() is not None)
    director.reject(note='too fast, ants overshoot trails')

    director.set_mode(DirectorMode.AUTO)
    director.tick(20.0, observe)
    assert wait_for(lambda: director.status()['decisions'] == 2)
    system = backend.messages[0]['content']
    assert 'Prefer scouts.' in system
    assert 'too fast, ants overshoot trails' in system
    director.apply_ready(store, colony)
    assert abs(store.params['ant_max_velocity'] - 2.3) < 1e-9


def test_bad_reply_is_recorded_as_failed():
    colony, food, pheromones = make_world()
    director = ColonyDirector(MindConfig(mode=DirectorMode.AUTO, log_path=None),
                              backend=ScriptedBackend('I think the ants are fine.'))
    director.tick(0.0, lambda: build_observation(colony, food, pheromones, default_params(), 0.0))
    assert wait_for(lambda: director.status()['decisions'] == 1)
    assert director.history()[-1].status == ProposalStatus.FAILED
    assert director.status()['last_error']


class FakeOpenAI(BaseHTTPRequestHandler):
    last_body = None

    def do_POST(self):
        FakeOpenAI.last_body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        content = json.dumps({'rationale': 'fake', 'params': {'food_trail_decay': 0.05}})
        data = json.dumps({'choices': [{'message': {'role': 'assistant', 'content': content}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


def test_openai_compatible_client_round_trip():
    server = ThreadingHTTPServer(('127.0.0.1', 0), FakeOpenAI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        config = MindConfig(base_url=f'http://127.0.0.1:{server.server_address[1]}/v1', model='tiny')
        reply = OpenAICompatibleClient().complete([{'role': 'user', 'content': 'hi'}], config)
        assert json.loads(reply)['params'] == {'food_trail_decay': 0.05}
        assert FakeOpenAI.last_body['model'] == 'tiny'
        assert FakeOpenAI.last_body['response_format'] == {'type': 'json_object'}
    finally:
        server.shutdown()


def _http(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


def test_control_server_review_and_tune():
    colony, food, pheromones = make_world()
    backend = ScriptedBackend(json.dumps({'rationale': 'r', 'params': {'food_trail_strength': 1.3}}))
    director = ColonyDirector(MindConfig(mode=DirectorMode.OFF, log_path=None), backend=backend)
    server = ControlServer(director, port=0).start()
    base = f'http://127.0.0.1:{server.address[1]}'
    store = ParamStore()
    try:
        result = _http('POST', base + '/config', {'mode': 'suggest', 'temperature': 0.1,
                                                   'locked_params': ['diffusion_rate']})
        assert result['config']['mode'] == 'suggest' and result['config']['temperature'] == 0.1

        _http('POST', base + '/decide')
        director.tick(0.0, lambda: build_observation(colony, food, pheromones, store.params, 0.0))
        assert wait_for(lambda: _http('GET', base + '/status')['pending'] is not None)
        pending = _http('GET', base + '/status')['pending']

        approved = _http('POST', base + f"/proposals/{pending['id']}/approve",
                         {'params': {'food_trail_strength': 1.1}, 'note': 'a bit less'})
        assert approved['status'] == 'approved'
        director.apply_ready(store, colony)
        assert store.params['food_trail_strength'] == 1.1
        assert _http('GET', base + '/proposals')[-1]['status'] == 'applied'
    finally:
        server.stop()


if __name__ == '__main__':
    tests = [obj for name, obj in list(globals().items()) if name.startswith('test_') and callable(obj)]
    for test in tests:
        test()
        print(f'✓ {test.__name__}')
    print(f'All {len(tests)} director tests passed')
