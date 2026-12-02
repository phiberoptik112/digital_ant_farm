"""Backends the director can ask for a decision. All return the model's raw reply text."""
import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Protocol

from mind.config import MindConfig


class LLMError(RuntimeError):
    pass


class DecisionBackend(Protocol):
    def complete(self, messages: List[Dict[str, str]], config: MindConfig) -> str: ...


class OpenAICompatibleClient:
    """POSTs to ``{base_url}/chat/completions``. Works with Ollama, llama.cpp, LM Studio, vLLM."""

    def complete(self, messages: List[Dict[str, str]], config: MindConfig) -> str:
        body: Dict[str, Any] = {
            'model': config.model,
            'messages': messages,
            'temperature': config.temperature,
            'max_tokens': config.max_tokens,
            'stream': False,
        }
        if config.json_mode:
            body['response_format'] = {'type': 'json_object'}
        headers = {'Content-Type': 'application/json'}
        if config.api_key:
            headers['Authorization'] = f'Bearer {config.api_key}'
        url = config.base_url.rstrip('/') + '/chat/completions'
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=config.request_timeout_s) as response:
                payload = json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', errors='replace')[:300]
            raise LLMError(f'HTTP {exc.code} from {url}: {detail}') from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f'cannot reach {url}: {exc}') from exc
        try:
            return payload['choices'][0]['message']['content'] or ''
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f'unexpected response shape: {str(payload)[:300]}') from exc


class HeuristicClient:
    """Rule-based stand-in with the same reply format. Lets the loop run without any model."""

    def complete(self, messages: List[Dict[str, str]], config: MindConfig) -> str:
        observation = json.loads(messages[-1]['content'].split('\n', 1)[1])
        colony = observation['colony']
        params = {name: p['value'] for name, p in observation['parameters'].items()}
        food_ratio = colony['food_storage'] / max(1.0, colony['max_food_storage'])
        sources = observation['food']['available_sources']

        changes: Dict[str, float] = {}
        spawn = []
        if food_ratio < 0.25:
            changes['food_trail_strength'] = params['food_trail_strength'] * 1.3
            changes['ant_detection_radius'] = params['ant_detection_radius'] + 5
            rationale = 'Food is low: strengthen recruitment trails and widen food detection.'
        elif sources == 0:
            changes['home_trail_decay'] = params['home_trail_decay'] * 0.8
            rationale = 'No food visible: keep explored ground marked longer so searchers spread out.'
        elif food_ratio > 0.6 and colony['population'] < colony['max_population']:
            spawn.append({'caste': 'WORKER', 'count': 2})
            rationale = 'Food is plentiful and there is room: add foragers.'
        else:
            rationale = 'Colony is stable; holding parameters.'
        return json.dumps({'rationale': rationale, 'params': changes, 'spawn': spawn})


def make_backend(config: MindConfig) -> DecisionBackend:
    if config.backend == 'heuristic':
        return HeuristicClient()
    if config.backend == 'openai':
        return OpenAICompatibleClient()
    raise ValueError(f'unknown backend {config.backend!r} (expected "openai" or "heuristic")')
