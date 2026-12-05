"""Stdlib-only (urllib) local Ollama proxy client with streaming, tool discovery, and timeouts.

Browser never talks to Ollama directly; the local Python server proxies requests to preserve CSP.
No model names are hardcoded.
"""

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

DEFAULT_TIMEOUT = 60


def get_ollama_host():
    host = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip().rstrip("/")
    if "://" not in host:
        host = "http://" + host
    return host


def is_local_host(host=None):
    host = host or get_ollama_host()
    hostname = (urlsplit(host).hostname or "").lower()
    return hostname in {"127.0.0.1", "localhost", "::1"}


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host=None, timeout=DEFAULT_TIMEOUT):
        self.host = (host or get_ollama_host()).rstrip("/")
        self.timeout = timeout

    def _request_json(self, path, payload=None, timeout=None):
        url = self.host + path
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        try:
            with urlopen(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise OllamaError(f"Ollama HTTP {exc.code} hatası: {body or exc.reason}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise OllamaError(
                f"Yerel Ollama sunucusuna ({self.host}) bağlanılamadı. Ollama'nın açık olduğundan emin olun."
            ) from exc

    def health(self):
        try:
            tags = self.list_tags(timeout=3)
            return {
                "available": True,
                "host": self.host,
                "is_local": is_local_host(self.host),
                "model_count": len(tags),
            }
        except OllamaError as exc:
            return {
                "available": False,
                "host": self.host,
                "is_local": is_local_host(self.host),
                "error": str(exc),
                "model_count": 0,
            }

    def list_tags(self, timeout=5):
        data = self._request_json("/api/tags", timeout=timeout)
        return data.get("models") or []

    def show_model(self, name, timeout=5):
        return self._request_json("/api/show", {"name": name}, timeout=timeout)

    def discover_tool_models(self):
        """Return installed models that support tool calling via /api/tags + /api/show."""
        models = self.list_tags()
        candidates = []
        for m in models:
            name = m.get("name") or ""
            if not name:
                continue
            try:
                info = self.show_model(name)
            except OllamaError:
                continue
            caps = [str(c).lower() for c in (info.get("capabilities") or [])]
            template = str(info.get("template") or "")
            supports_tools = ("tools" in caps) or (".Tools" in template and "embed" not in name.lower())
            if supports_tools and "embedding" not in caps and "embed" not in name.lower():
                candidates.append({
                    "name": name,
                    "digest": m.get("digest", ""),
                    "size": m.get("size", 0),
                    "capabilities": caps,
                    "parameter_size": (info.get("details") or {}).get("parameter_size", ""),
                })
        return candidates

    def chat(self, model, messages, tools=None, temperature=0.1, timeout=None, think=False):
        """Synchronous /api/chat call returning normalized message dict + elapsed_ms."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if think is False:
            payload["think"] = False
        if tools:
            payload["tools"] = tools
        t0 = time.perf_counter()
        data = self._request_json("/api/chat", payload, timeout=timeout or self.timeout)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        msg = data.get("message") or {}
        return {
            "role": msg.get("role", "assistant"),
            "content": msg.get("content") or "",
            "tool_calls": msg.get("tool_calls") or [],
            "elapsed_ms": elapsed_ms,
        }

    def chat_stream(self, model, messages, tools=None, temperature=0.1, timeout=None, stop_event=None, think=False):
        """Yield incremental chunks from /api/chat with stream=True; supports stop_event."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        }
        if think is False:
            payload["think"] = False
        if tools:
            payload["tools"] = tools
        url = self.host + "/api/chat"
        req = Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=timeout or self.timeout) as resp:
                for raw_line in resp:
                    if stop_event is not None and stop_event.is_set():
                        break
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    chunk = json.loads(line)
                    msg = chunk.get("message") or {}
                    yield {
                        "delta": msg.get("content") or "",
                        "tool_calls": msg.get("tool_calls") or [],
                        "done": bool(chunk.get("done")),
                    }
        except HTTPError as exc:
            raise OllamaError(f"Ollama akış HTTP {exc.code} hatası.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise OllamaError(
                f"Yerel Ollama sunucusuna ({self.host}) bağlanılamadı. Ollama'nın açık olduğundan emin olun."
            ) from exc
