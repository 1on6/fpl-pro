import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.fpl_engine import get_fpl_dashboard
from backend.news_engine import get_pl_news
from backend.experts_engine import get_real_experts
from backend.gemini_engine import run_ai_action


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send(400, {"error": "Invalid JSON"})
            return

        action = body.get("action", "briefing")
        question = body.get("question", "")
        history = body.get("history") if isinstance(body.get("history"), list) else []
        api_key = self.headers.get("X-Gemini-Key") or body.get("api_key")

        try:
            fpl_data = get_fpl_dashboard(force_refresh=False)
            news_data = get_pl_news(force_refresh=False) if action == "translate_news" else None
            experts_data = get_real_experts(fpl_data, force_refresh=False) if action == "translate_experts" else None
            res = run_ai_action(
                action=action,
                api_key=api_key,
                fpl_data=fpl_data,
                news_data=news_data,
                experts_data=experts_data,
                question=question,
                history=history,
            )
            self._send(200, res)
        except ValueError as ve:
            self._send(400, {"error": str(ve)})
        except Exception as exc:
            self._send(502, {"error": str(exc)})

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)
