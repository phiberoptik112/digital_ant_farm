# Colony Director: local LLM with a human in the loop

The colony director lets a local LLM steer the colony. It works at the **colony** level, not
per ant: every `interval_s` seconds of sim time it gets a compact JSON snapshot. It replies with
changes to the same knobs the Colony Behavior sliders control, plus optional spawn requests.
A human reviews those proposals, edits them, or lets them through automatically, inside
guardrails the human sets.

The model is never called per ant or per frame. Per-ant sense/decide/move stays in the cheap
numeric path. At most one model request is in flight, on a worker thread, so a slow model
cannot drop the frame rate.

```
 sim (main thread)                worker thread              human
 ─────────────────                ─────────────              ─────
 tick() ─ observation ──────────▶ LLM /chat/completions
                                  parse + guardrails
                                  ── proposal ─────────────▶ HUD  Y / N
                                                             HTTP approve / reject / edit
 apply_ready() ◀── approved ───────────────────────────────── (or AUTO mode)
   queen sliders + spawns
```

## Run it

1. Start any OpenAI-compatible local server and pull a model, for example
   [Ollama](https://ollama.com): `ollama pull qwen2.5:7b`. llama.cpp `llama-server`, LM Studio
   and vLLM also work; point `base_url` at their `/v1`.
2. `cp mind_config.example.json mind_config.json` and edit it, or use environment variables:
   `ANT_MIND_MODE`, `ANT_MIND_MODEL`, `ANT_MIND_BASE_URL`, `ANT_MIND_BACKEND`,
   `ANT_MIND_INTERVAL_S`, `ANT_MIND_PORT`, `ANT_MIND_CONFIG`.
3. `python src/main.py`

There is no model? Set `"backend": "heuristic"` to run the same loop with a built-in rule-based
stand-in.

## Modes

| Mode | Behavior |
|---|---|
| `off` | No automatic requests. `D` (or `POST /decide`) still asks for one proposal. |
| `suggest` | Each proposal waits for a human. No new request while one is pending. |
| `auto` | Proposals apply as soon as they pass the guardrails. |

In game: `L` cycles the mode, `D` asks now, `Y` / `N` approves or rejects the pending proposal.
The bottom-left HUD shows the mode, any pending proposal, its rationale, and errors.

## Human tuning knobs (`mind_config.json`, or live via `POST /config`)

- **Guardrails:** `max_step_fraction` caps the change per decision, as a fraction of a slider's
  range. `locked_params` are off-limits to the model. `allow_spawn`, `max_spawn_per_decision` and
  `spawn_food_reserve` (spawning never dips below this) limit spawning. Every value is also
  clamped to its slider range.
- **Steering:** `operator_notes` is free-form guidance added to every prompt. `system_prompt`
  replaces the whole persona.
- **Feedback loop:** the last `history_in_prompt` decisions go back into the prompt, with their
  verdict and your reject/approve note. A rejection reason ("don't spawn soldiers") steers later
  proposals.
- **Model:** `model`, `temperature`, `max_tokens`, `json_mode` (turn off if your server rejects
  `response_format`), `interval_s`, `request_timeout_s`.

## Control API (http://127.0.0.1:8765)

```bash
curl localhost:8765/status                                   # mode, pending proposal, last error
curl -XPOST localhost:8765/config -d '{"mode":"suggest","temperature":0.2,"operator_notes":"Food first."}'
curl localhost:8765/proposals                                # recent decisions and verdicts
curl localhost:8765/proposals/7                              # includes the snapshot the model saw
curl -XPOST localhost:8765/proposals/7/approve -d '{"note":"ok"}'
curl -XPOST localhost:8765/proposals/7/approve -d '{"params":{"food_trail_strength":1.1}}'   # edit, then approve
curl -XPOST localhost:8765/proposals/7/reject  -d '{"note":"trails are already too strong"}'
curl -XPOST localhost:8765/decide                            # ask now
curl localhost:8765/prompt                                   # exact messages the model would get
```

The API binds to localhost only. Every decision, approval, rejection and application is appended
to `mind_log.jsonl`, with the snapshot for each decision, for later analysis or fine-tuning.

## Code

| File | Role |
|---|---|
| `src/mind/params.py` | Single list of tunable parameters (ranges, defaults, meaning). The queen sliders use it too. |
| `src/mind/observation.py` | Builds the JSON snapshot on the main thread. |
| `src/mind/llm_client.py` | OpenAI-compatible HTTP client (stdlib only) and the heuristic backend. |
| `src/mind/proposal.py` | Reply parsing (tolerates prose and code fences) and guardrails. |
| `src/mind/director.py` | Cadence, worker thread, approval state, prompt with history, apply on main thread. |
| `src/mind/control_server.py` | The HTTP control plane. |
| `test_mind.py` | Tests, including a fake OpenAI server. |

Adding a new action type (for example, marking a food patch as preferred) means extending
the reply schema in `config.DEFAULT_SYSTEM_PROMPT`, `proposal.parse_proposal` and
`proposal.apply_guardrails`, and `director.apply_ready`.
