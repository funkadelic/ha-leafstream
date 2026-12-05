"""Request helper that records status and body without printing the token, and the redactor."""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

PORT = 16021
EFFECTS = "/effects"
EFFECT_SELECT = "/effects/select"
STATE = "/state"
STATE_ON = "/state/on"
TIMEOUT = 2.0
TOKEN_PLACEHOLDER = "REDACTED"
SERIAL_PLACEHOLDER = "S0000000000"
NAME_PLACEHOLDER = "Nanoleaf Lights"
IPV4_PLACEHOLDER = "192.0.2.1"
MAC_PLACEHOLDER = "00:00:5E:00:53:00"

_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
_ID_KEY = re.compile(r"(?i)serial|name$|mac$|^(?:ssid|ip|location|lat|lon)$")


class Recorder:
    """Sends controller requests and keeps one record per request."""

    def __init__(self, host: str, token: str) -> None:
        self.host = host
        self.token = token
        self.start = time.monotonic()
        self.step = ""
        self.records: list[dict[str, Any]] = []

    def request(self, method: str, path: str, body: Any = None, *, token: str | None = None, log: bool = True) -> dict[str, Any]:
        """Send one request, record it, and return the record. Errors become data."""
        status: int | None = None
        try:
            url = f"http://{self.host}:{PORT}/api/v1/{self.token if token is None else token}{path}"
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(url, data=data, method=method)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                status, text = resp.status, resp.read().decode(errors="replace")
        except urllib.error.HTTPError as err:
            status = err.code
            try:
                text = err.read().decode(errors="replace")
            except OSError, http.client.HTTPException:
                text = type(err).__name__
        except (OSError, http.client.HTTPException, TypeError, ValueError) as err:
            text = type(err).__name__
        try:
            parsed: Any = json.loads(text)
        except ValueError:
            parsed = text
        record = {
            "step": self.step,
            "t": round(time.monotonic() - self.start, 3),
            "method": method,
            "path": path,
            "status": status,
            "body": parsed,
        }
        if log:
            self.log(record)
        return record

    def log(self, record: dict[str, Any]) -> None:
        """Keep a record and print its progress line; the path never carries the token."""
        self.records.append(record)
        print(f"{record['step']} {record['method']} {record['path']} {record['status']}")

    def note(self, name: str, body: Any) -> None:
        """Record a non-HTTP fact, such as a prompt answer or a measured gap."""
        self.records.append(
            {
                "step": self.step,
                "t": round(time.monotonic() - self.start, 3),
                "method": "NOTE",
                "path": name,
                "status": None,
                "body": body,
            }
        )
        print(f"{self.step} {name}: {body}")


def collect_secrets(host: str, token: str, records: list[dict[str, Any]]) -> dict[str, str]:
    """Map the token, the host and each body's top-level serialNo and name to their placeholders."""
    secrets = {token: TOKEN_PLACEHOLDER, host: IPV4_PLACEHOLDER}
    for rec in records:
        body = rec["body"]
        if isinstance(body, dict):
            for key, placeholder in (("serialNo", SERIAL_PLACEHOLDER), ("name", NAME_PLACEHOLDER)):
                if isinstance(body.get(key), str):
                    secrets[body[key]] = placeholder
    return secrets


def _replace(text: str, secrets: dict[str, str]) -> str:
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            text = text.replace(secret, secrets[secret])
    return text


def mask(obj: Any, secrets: dict[str, str]) -> Any:
    """Replace the secret strings inside a structure; everything else is kept."""
    if isinstance(obj, dict):
        return {key: mask(value, secrets) for key, value in obj.items()}
    if isinstance(obj, list):
        return [mask(value, secrets) for value in obj]
    return _replace(obj, secrets) if isinstance(obj, str) else obj


def _placeholder(key: str) -> str:
    lowered = key.lower()
    if "serial" in lowered:
        return SERIAL_PLACEHOLDER
    return NAME_PLACEHOLDER if lowered.endswith("name") else TOKEN_PLACEHOLDER


def redact(obj: Any, secrets: dict[str, str]) -> Any:
    """Mask secrets, identifying keys, IPv4 and MAC addresses in a new structure."""
    if isinstance(obj, dict):
        return {key: _placeholder(key) if _ID_KEY.search(key) else redact(value, secrets) for key, value in obj.items()}
    if isinstance(obj, list):
        return [redact(value, secrets) for value in obj]
    if isinstance(obj, str):
        return _MAC.sub(MAC_PLACEHOLDER, _IPV4.sub(IPV4_PLACEHOLDER, _replace(obj, secrets)))
    return obj
