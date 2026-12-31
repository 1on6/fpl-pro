import json
import mimetypes
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.fpl_engine import get_fpl_dashboard
from backend.news_engine import get_pl_news
from backend.experts_engine import get_real_experts
from backend.gemini_engine import run_ai_action

mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("application/javascript", ".js")


class FPLRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        sys.stdout.write(f"[FPL-Pro] {self.address_string()} - {format % args}\n")
        sys.stdout.flush()

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        force = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")

        if path == "/api/health":
            return self._send_json(200, {"ok": True, "service": "FPL Pro Arabia"})

        if path == "/api/fpl":
            try:
                data = get_fpl_dashboard(force_refresh=force)
                return self._send_json(200, data)
            except Exception as exc:
                return self._send_json(502, {"error": str(exc)})

        if path == "/api/news":
            try:
                data = get_pl_news(force_refresh=force)
                return self._send_json(200, data)
            except Exception as exc:
                return self._send_json(502, {"error": str(exc)})

        if path == "/api/experts":
            try:
                fpl_data = get_fpl_dashboard(force_refresh=False)
                data = get_real_experts(fpl_data, force_refresh=force)
                return self._send_json(200, data)
            except Exception as exc:
                return self._send_json(502, {"error": str(exc)})

        # Static file serving from public/
        rel_path = "index.html" if path in ("/", "") else path.lstrip("/")
        safe_path = (PUBLIC_DIR / rel_path).resolve()
        if not str(safe_path).startswith(str(PUBLIC_DIR.resolve())) or not safe_path.is_file():
            # SPA fallback to index.html for non-file paths
            if "." not in Path(rel_path).name:
                safe_path = PUBLIC_DIR / "index.html"
            else:
                self.send_error(404, "File not found")
                return

        mime, _ = mimetypes.guess_type(str(safe_path))
        if not mime:
            mime = "application/octet-stream"
        data = safe_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8" if mime.startswith("text/") or "json" in mime or "javascript" in mime else mime)
        self.send_header("Content-Length", str(len(data)))
        if safe_path.name == "sw.js":
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/ai":
            return self._send_json(404, {"error": "Endpoint not found"})

        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._send_json(400, {"error": "Invalid JSON body"})

        action = body.get("action", "briefing")
        question = body.get("question", "")
        history = body.get("history") if isinstance(body.get("history"), list) else []
        api_key = self.headers.get("X-Gemini-Key") or body.get("api_key")

        try:
            fpl_data = get_fpl_dashboard(force_refresh=False)
            news_data = get_pl_news(force_refresh=False) if action == "translate_news" else None
            experts_data = get_real_experts(fpl_data, force_refresh=False) if action == "translate_experts" else None
            result = run_ai_action(
                action=action,
                api_key=api_key,
                fpl_data=fpl_data,
                news_data=news_data,
                experts_data=experts_data,
                question=question,
                history=history,
            )
            return self._send_json(200, result)
        except ValueError as ve:
            return self._send_json(400, {"error": str(ve)})
        except Exception as exc:
            return self._send_json(502, {"error": str(exc)})


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "0.0.0.0")
    server = ThreadingHTTPServer((host, port), FPLRequestHandler)
    print(f"\n==========================================")
    print(f"  FPL Pro Arabia is running!")
    print(f"  Open: http://localhost:{port}")
    print(f"==========================================\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
