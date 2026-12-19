"""One non-streaming HTTPS request in a child so the probe deadline includes DNS."""

import http.client
import json
import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

TRANSIENT = {408, 429, 500, 502, 503, 504, 529}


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


def request(model, url_var, key_var, prompt):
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
        if response.status in TRANSIENT:
            return f"http_{response.status}", None
        if response.status != 200:
            return "rejected", None
        obj = json.loads(response.read(4_000_001))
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
    try:
        output, model, url_var, key_var = sys.argv[1:]
        reason, answer = request(model, url_var, key_var, sys.stdin.buffer.read().decode())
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
    sys.exit(0 if reason == "ok" else 1)
