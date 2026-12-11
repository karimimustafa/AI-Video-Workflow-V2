"""Test doubles: a local stand-in for Ollama that answers both model roles, a fake Whisper, and synthetic media.
No GPU, model or real footage is needed for any test."""
from __future__ import annotations

import json
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

DESC = ("Mikel Arteta discusses Bukayo Saka's fitness ahead of the weekend, explaining the medical staff's plan, "
        "the squad rotation and why patience matters for the rest of a demanding season for Arsenal.")


class Handler(BaseHTTPRequestHandler):
    mode = "ok"        # ok | merge | long | bad_json | not_pulled
    seen: list = []

    def log_message(self, *a):
        pass

    def _send(self, code: int, payload: dict):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": "translategemma:12b"}, {"name": "gemma3:12b"}]})
        elif self.path == "/api/ps":
            self._send(200, {"models": []})
        else:
            self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.seen.append(body)
        if Handler.mode == "not_pulled":
            return self._send(404, {"error": f"model \"{body['model']}\" not found, try pulling it first"})
        if self.path == "/api/generate":
            return self._send(200, {})
        if "format" not in body:                                   # translator: plain text
            text = body["messages"][0]["content"].split("\n\n\n", 1)[1]
            lines = text.split("\n")
            if Handler.mode == "merge" and len(lines) > 1:
                out = " ".join(lines)
            elif Handler.mode == "long":
                out = "\n".join("Jonas Keller hat heute Abend ganze neunzig Minuten durchgespielt nach langer, langer Pause"
                                if "Keller" in l else "T " + l for l in lines)
            else:
                out = "\n".join("T " + l for l in lines)
            return self._send(200, {"message": {"content": out}})
        if Handler.mode == "bad_json":
            return self._send(200, {"message": {"content": "not json"}})
        req = body["format"]["required"]
        user = body["messages"][1]["content"]
        if "corrections" in req:
            first = user.split("\n")[0]
            n, text = first.split(": ", 1)
            content = {"corrections": [{"block": int(n), "text": text.replace("Sacca", "Saka"), "reason": "name"},
                                       {"block": int(n) + 1, "text": "Completely different invented sentence here", "reason": "x"}],
                       "questions": [int(n), 99], "doubtful": [{"block": int(n) + 1, "word": "pressed", "note": "check"}]}
        elif "fixes" in req:
            blocks = [int(b) for b in re.findall(r"^Block (\d+)$", user, flags=re.M)]
            content = {"fixes": [{"block": b, "text": "Jonas Keller spielte 90 Minuten." if "Keller" in user else "Kurz."}
                                 for b in blocks] + [{"block": 999, "text": "out of range"}]}
        elif "issues" in req:
            content = {"issues": [{"block": 1, "type": "football term", "problem": "test finding", "suggestion": "fixed"},
                                  {"block": 99, "type": "name", "problem": "out of range", "suggestion": "x"}]}
        else:
            content = {"title": "Mikel Arteta on Bukayo Saka", "description": DESC}
        self._send(200, {"message": {"content": json.dumps(content)}})


def ollama():
    """Start the fake server. Returns (server, host); call server.shutdown() when done."""
    Handler.mode, Handler.seen = "ok", []
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


class FakeWhisper:
    name = "fake"

    def __init__(self, words, language="en"):
        self.words, self.language, self.calls = words, language, []

    def transcribe(self, wav, language, prompt, detect_wav, allowed):
        self.calls.append({"wav": wav, "language": language, "prompt": prompt, "detect_wav": detect_wav, "allowed": allowed})
        return {"words": list(self.words), "language": language or self.language, "backend": self.name,
                "model": "fake", "device": "cpu", "seconds": 0.0}


def video(path, seconds=20, size="1280x720", audio=True):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=f=300:d={seconds}", "-shortest"]
    subprocess.run(cmd + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path
