"""One non-streaming HTTPS request in a child so the probe deadline includes DNS."""

import http.client
import json
import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

TRANSIENT = {408, 429, 500, 502, 503, 504, 529}


def counts(raw, chat=False):
    """Read one request, never cumulative totals. Cache hits are part of input."""
    if not isinstance(raw, dict):
        return {}
    if chat:
        inp, out = raw.get("prompt_tokens"), raw.get("completion_tokens")
        details = raw.get("prompt_tokens_details")
        hit = details.get("cached_tokens") if isinstance(details, dict) else None
        if hit is None:
            hit = raw.get("prompt_cache_hit_tokens")
    else:
        inp, out, hit = (raw.get(k) for k in ("input_tokens", "output_tokens", "cached_input_tokens"))
    writes = raw.get("cache_write_input_tokens")
    total = raw.get("total_tokens")
    if any(type(n) is not int or not 0 <= n <= 10**13 for n in (inp, out)):
        return {}
    if total is not None and (type(total) is not int or total != inp + out):
        return {}
    if (
        any(n is not None and (type(n) is not int or not 0 <= n <= inp) for n in (hit, writes))
        or (hit or 0) + (writes or 0) > inp
    ):
        hit = writes = None
    return dict(input=inp, cached=hit, output=out, writes=writes)


def endpoint(value):
    """Parse the endpoint without including the URL in validation errors."""
    try:
        url = urlsplit(value)
        if (
            url.scheme == "https"
            and url.hostname
            and url.username is None
            and not url.query
            and not url.fragment
            and url.path.endswith("/chat/completions")
            and url.port != 0
            and not url.netloc.endswith(":")
        ):
            return url.hostname, url.port or 443, url.path
    except ValueError:
        pass
    return None


def request(model, url_var, key_var, prompt, usage=None):
    url = endpoint(os.environ[url_var])
    key = os.environ[key_var]
    if url is None or not key or not all("!" <= c <= "~" for c in key):
        return "configuration", None
    host, port, path = url
    conn = http.client.HTTPSConnection(host, port, timeout=600)
    try:
        data = json.dumps(
            {"model": model, "stream": False, "messages": [{"role": "user", "content": prompt}]}
        )
        conn.request(
            "POST", path, data, {"Content-Type": "application/json", "Authorization": "Bearer " + key}
        )
        response = conn.getresponse()
        if 400 <= response.status <= 599:
            return f"http_{response.status}", None
        if response.status != 200:
            return "rejected", None
        obj = json.loads(response.read(4_000_001))
        if usage is not None:
            usage.update(counts(obj.get("usage"), chat=True))
        (choice,) = obj["choices"]
        message = choice["message"]
        if (
            choice.get("finish_reason") != "stop"
            or message.get("tool_calls")
            or message.get("function_call")
            or message.get("role") != "assistant"
            or not isinstance(message.get("content"), str)
        ):
            return "invalid_response", None
        return "ok", message["content"]
    finally:
        conn.close()


if __name__ == "__main__":
    usage = {}
    try:
        output, model, url_var, key_var = sys.argv[1:]
        reason, answer = request(model, url_var, key_var, sys.stdin.buffer.read().decode(), usage)
        if answer is not None:
            with Path(output).open("x", encoding="utf-8") as stream:
                stream.write(answer)
    except (TimeoutError, socket.timeout):
        reason = "timeout"
    except (ConnectionRefusedError, ConnectionResetError, http.client.RemoteDisconnected):
        reason = "unavailable"
    except Exception:
        # Never echo a URL, a key, a response body or the input.
        reason = "configuration_or_protocol"
    print(reason)
    if usage:
        print(json.dumps(usage))
    sys.exit(0 if reason == "ok" else 1)
