"""Validate all routes before a probe can leave the machine."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
ENV = re.compile(r"[A-Z_][A-Z_0-9]*")


def width(value):
    if value == "all":
        return value
    if type(value) is int and value > 0:
        return value
    raise ValueError("parallelism must be a positive integer or 'all'")


@dataclass(frozen=True)
class Route:
    name: str
    model: str
    backend: str
    provider: str = ""
    profile: str = ""
    url_env: str = ""
    key_env: str = ""


def parse_route(name, fields):
    if not NAME.fullmatch(name) or not isinstance(fields, dict):
        raise ValueError("invalid route table")
    backend = fields.get("backend")
    options = {"codex": {"profile", "provider"}, "codex-tf": {"provider"}, "chat": {"url_env", "key_env"}}
    if (
        not isinstance(backend, str)
        or backend not in options
        or set(fields) - {"model", "backend"} - options[backend]
        or not all(isinstance(v, str) and v for v in fields.values())
    ):
        raise ValueError(f"invalid fields on route {name}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]*", fields.get("model", "")):
        raise ValueError(f"invalid model on route {name}")
    if backend in ("codex", "codex-tf") and not NAME.fullmatch(fields.get("provider", "")):
        raise ValueError(f"set a provider for {name}")
    if "profile" in fields and not NAME.fullmatch(fields["profile"]):
        raise ValueError(f"invalid profile for {name}")
    if backend == "chat" and not all(ENV.fullmatch(fields.get(k, "")) for k in options[backend]):
        raise ValueError(f"set url_env and key_env for {name}")
    return Route(name=name, **fields)


@dataclass(frozen=True)
class Config:
    routes: dict[str, Route]
    default: str
    parallelism: int | str
    probe_seconds: int

    def choices(self, prefer=None, route=None):
        if prefer is not None and route is not None:
            raise ValueError("choose either a preference or a pin")
        start = route if route is not None else (prefer if prefer is not None else self.default)
        if start not in self.routes:
            raise ValueError("unknown route")
        if route:
            return [self.routes[start]]
        return list(self.routes.values())[list(self.routes).index(start) :]


def load(path: Path):
    try:
        with path.open("rb") as stream:
            doc = tomllib.load(stream)
    except FileNotFoundError:
        raise ValueError(f"configuration file not found: {path}")
    if set(doc) - {"default", "parallelism", "probe_seconds", "routes"}:
        raise ValueError("unknown configuration option")
    if not isinstance(doc.get("routes"), dict):
        raise ValueError("expected named route tables")
    routes = {k: parse_route(k, v) for k, v in doc["routes"].items()}
    default = doc.get("default")
    if not isinstance(default, str) or default not in routes:
        raise ValueError("unknown default")
    seconds = doc.get("probe_seconds", 90)
    if type(seconds) is not int or not 1 <= seconds <= 90:
        raise ValueError("probe_seconds must be an integer from 1 to 90")
    return Config(routes, default, width(doc.get("parallelism", "all")), seconds)
