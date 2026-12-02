"""Local HTTP control plane for the director: review proposals and retune it while the sim runs.

GET  /                         this help text
GET  /status                   mode, model, pending proposal, last error
GET  /config                   current MindConfig (api key masked)
POST /config                   {"mode": "suggest", "temperature": 0.2, "operator_notes": "...", ...}
GET  /proposals?limit=20       recent proposals, newest last
GET  /proposals/<id>           one proposal, including the observation the model saw
POST /proposals/<id>/approve   {"note": "...", "params": {...optional edited params...}}
POST /proposals/<id>/reject    {"note": "why"}   (the note is shown to the model next time)
POST /decide                   ask for a decision now
GET  /prompt                   the exact messages the model would receive for the latest snapshot
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from mind.director import ColonyDirector

_PROPOSAL_ACTION = re.compile(r'^/proposals/(\d+)(?:/(approve|reject))?$')


class ControlServer:
    def __init__(self, director: ColonyDirector, host: str = '127.0.0.1', port: int = 8765,
                 latest_observation: Optional[Callable[[], Optional[Dict[str, Any]]]] = None):
        self.director = director
        self.latest_observation = latest_observation or (lambda: None)
        handler = self._make_handler()
        self._server = ThreadingHTTPServer((host, port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name='mind-control', daemon=True)

    @property
    def address(self) -> Tuple[str, int]:
        return self._server.server_address[:2]

    def start(self) -> 'ControlServer':
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _route(self, method: str, path: str, query: Dict[str, Any], body: Dict[str, Any]) -> Tuple[int, Any]:
        director = self.director
        if method == 'GET' and path in ('', '/'):
            return 200, __doc__
        if method == 'GET' and path == '/status':
            return 200, director.status()
        if path == '/config':
            if method == 'POST':
                applied = director.update_config(body)
                return 200, {'applied': applied, 'config': director.config.to_dict()}
            return 200, director.config.to_dict()
        if method == 'GET' and path == '/proposals':
            limit = int(query.get('limit', ['20'])[0])
            return 200, [p.to_dict() for p in director.history(limit)]
        if method == 'POST' and path == '/decide':
            director.request_now()
            return 202, {'requested': True}
        if method == 'GET' and path == '/prompt':
            observation = self.latest_observation()
            if observation is None:
                return 404, {'error': 'no observation yet'}
            return 200, director.build_messages(observation)
        match = _PROPOSAL_ACTION.match(path)
        if match:
            proposal_id, action = int(match.group(1)), match.group(2)
            if action is None and method == 'GET':
                proposal = director.get(proposal_id)
                if proposal is None:
                    return 404, {'error': f'no proposal {proposal_id}'}
                return 200, proposal.to_dict(include_observation=True)
            if action and method == 'POST':
                try:
                    if action == 'approve':
                        proposal = director.approve(proposal_id, body.get('params'), body.get('note', ''))
                    else:
                        proposal = director.reject(proposal_id, body.get('note', ''))
                except KeyError as exc:
                    return 409, {'error': str(exc.args[0])}
                return 200, proposal.to_dict()
        return 404, {'error': f'no route {method} {path}'}

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                url = urlparse(self.path)
                body: Dict[str, Any] = {}
                length = int(self.headers.get('Content-Length') or 0)
                if length:
                    try:
                        body = json.loads(self.rfile.read(length).decode('utf-8'))
                    except (ValueError, UnicodeDecodeError):
                        self._send(400, {'error': 'body must be JSON'})
                        return
                try:
                    code, payload = server._route(method, url.path.rstrip('/'), parse_qs(url.query), body)
                except (ValueError, TypeError) as exc:
                    code, payload = 400, {'error': str(exc)}
                self._send(code, payload)

            def _send(self, code: int, payload: Any) -> None:
                if isinstance(payload, str):
                    data, content_type = payload.encode('utf-8'), 'text/plain; charset=utf-8'
                else:
                    data, content_type = json.dumps(payload, indent=2).encode('utf-8'), 'application/json'
                self.send_response(code)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._handle('GET')

            def do_POST(self) -> None:
                self._handle('POST')

            def log_message(self, *_args) -> None:
                pass

        return Handler
