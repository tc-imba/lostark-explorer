"""Secure standard-library client for an OpenAI-compatible Responses endpoint."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)


MODEL = "gpt-5.6-sol"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
USER_AGENT = "codex-cli/0.145.0"


class ConfigurationError(ValueError):
    """Raised for fail-closed credential or endpoint configuration."""


class Redactor:
    """Exact-value redaction registry for loaded sensitive configuration."""

    def __init__(self) -> None:
        self._values: set[str] = set()

    def register(self, value: Any) -> None:
        if isinstance(value, str) and value:
            self._values.add(value)
            parsed = urlsplit(value)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                self._values.add(parsed.netloc)
                if parsed.hostname:
                    self._values.add(parsed.hostname)
                if parsed.path and parsed.path != "/":
                    self._values.add(parsed.path)
        elif isinstance(value, Mapping):
            for nested in value.values():
                self.register(nested)
        elif isinstance(value, (list, tuple)):
            for nested in value:
                self.register(nested)

    def redact(self, value: Any) -> str:
        text = str(value)
        for secret in sorted(self._values, key=len, reverse=True):
            if secret:
                text = text.replace(secret, "[REDACTED]")
        text = re.sub(
            r"(?i)\b(?:bearer|key|token|secret)\s+[^\s,;]+",
            "[REDACTED]",
            text,
        )
        return text

    @property
    def values(self) -> tuple[str, ...]:
        return tuple(sorted(self._values))


@dataclass(frozen=True)
class ClientConfig:
    endpoint_url: str = field(repr=False)
    bearer_token: str = field(repr=False)
    mode: str
    wire_api: str
    redactor: Redactor = field(repr=False, compare=False)
    sensitive_values: tuple[str, ...] = field(repr=False, compare=False)
    secret_values: tuple[str, ...] = field(repr=False, compare=False)


class NoRedirectHandler(HTTPRedirectHandler):
    """Reject redirects so credentials are never forwarded to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _is_loopback(hostname: str | None) -> bool:
    if not hostname:
        return False
    if hostname.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_base_url(
    base_url: str, allow_remote_proxy: bool = False
) -> str:
    """Validate a provider base URL and append the Responses path."""
    try:
        parsed = urlsplit(base_url)
    except ValueError as exc:
        raise ConfigurationError("invalid provider URL") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError("provider URL must be absolute HTTP(S)")
    if parsed.username is not None or parsed.password is not None:
        raise ConfigurationError("provider URL must not contain user information")
    if parsed.query or parsed.fragment:
        raise ConfigurationError("provider URL must not contain query or fragment")
    loopback = _is_loopback(parsed.hostname)
    if not loopback and not allow_remote_proxy:
        raise ConfigurationError("remote provider requires explicit opt-in")
    if not loopback and parsed.scheme != "https":
        raise ConfigurationError("remote provider requires HTTPS")
    path = parsed.path.rstrip("/")
    endpoint_path = (
        path
        if path.endswith("/responses")
        else f"{path}/responses" if path else "/responses"
    )
    return urlunsplit(
        (parsed.scheme, parsed.netloc, endpoint_path, "", "")
    )


def _load_json(path: Path, redactor: Redactor) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError("credential store is unavailable or invalid") from exc
    if not isinstance(value, dict):
        raise ConfigurationError("credential store must be a JSON object")
    redactor.register(value)
    return value


def _load_toml(path: Path, redactor: Redactor) -> dict[str, Any]:
    try:
        with path.open("rb") as source:
            value = tomllib.load(source)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError("Codex configuration is unavailable or invalid") from exc
    return value


def _validate_explicit_auth_location(path: Path) -> Path:
    resolved = path.resolve()
    lowered = [part.casefold() for part in resolved.parts]
    public_sequence = ["apps", "story-explorer", "public"]
    if any(
        lowered[index : index + len(public_sequence)] == public_sequence
        for index in range(len(lowered) - len(public_sequence) + 1)
    ) or "dist" in lowered:
        raise ConfigurationError("explicit auth file cannot be in public output")
    try:
        repository = subprocess.run(
            ["git", "-C", str(resolved.parent), "rev-parse", "--show-toplevel"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return resolved
    try:
        relative = resolved.relative_to(Path(repository).resolve())
    except ValueError:
        return resolved
    tracked = subprocess.run(
        [
            "git",
            "-C",
            repository,
            "ls-files",
            "--error-unmatch",
            "--",
            relative.as_posix(),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )
    if tracked.returncode == 0:
        raise ConfigurationError("explicit auth file cannot be Git-tracked")
    return resolved


def _active_codex_config(raw: dict[str, Any]) -> dict[str, Any]:
    active = dict(raw)
    profile_name = raw.get("profile")
    profiles = raw.get("profiles")
    if isinstance(profile_name, str) and isinstance(profiles, dict):
        profile = profiles.get(profile_name)
        if isinstance(profile, dict):
            active.update(profile)
    return active


def _provider_settings(config: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
    provider_id = str(config.get("model_provider") or "openai")
    providers = config.get("model_providers") or {}
    provider = providers.get(provider_id, {}) if isinstance(providers, dict) else {}
    if not isinstance(provider, dict):
        raise ConfigurationError("active Codex provider is invalid")
    if provider_id == "openai":
        openai_base_url = config.get("openai_base_url")
        provider_base_url = provider.get("base_url")
        if (
            openai_base_url
            and provider_base_url
            and str(openai_base_url).rstrip("/")
            != str(provider_base_url).rstrip("/")
        ):
            raise ConfigurationError("conflicting OpenAI provider base URLs")
        base_url = openai_base_url or provider_base_url
        if not base_url:
            base_url = "https://api.openai.com/v1"
    else:
        base_url = provider.get("base_url")
    if not isinstance(base_url, str) or not base_url.strip():
        raise ConfigurationError("active Codex provider has no base URL")
    return provider_id, provider, base_url.strip()


def _reject_conflicting_provider_auth(provider: dict[str, Any]) -> None:
    conflicting = (
        "experimental_bearer_token",
        "http_headers",
        "env_http_headers",
        "query_params",
        "auth",
    )
    if any(provider.get(key) for key in conflicting):
        raise ConfigurationError("active provider has conflicting auth mechanisms")
    if provider.get("env_key") not in {None, "", "OPENAI_API_KEY"}:
        raise ConfigurationError("active provider uses an unsupported env key")
    wire_api = provider.get("wire_api", "responses")
    if wire_api != "responses":
        raise ConfigurationError("active provider must use the Responses wire API")


def resolve_client_config(
    *,
    env: Mapping[str, str] | None = None,
    auth_file: str | Path | None = None,
    codex_home: str | Path | None = None,
    allow_remote_proxy: bool = False,
) -> ClientConfig:
    """Resolve one complete credential mode without mixing sources."""
    environment = os.environ if env is None else env
    redactor = Redactor()
    api_url_present = "API_URL" in environment
    api_url = str(environment.get("API_URL") or "")
    if api_url_present:
        redactor.register(api_url)
    explicit_requested = api_url_present or auth_file is not None

    try:
        if explicit_requested:
            if not api_url.strip() or auth_file is None:
                raise ConfigurationError("explicit configuration is incomplete")
            explicit_auth_path = _validate_explicit_auth_location(Path(auth_file))
            credentials = _load_json(explicit_auth_path, redactor)
            key = credentials.get("KEY")
            if not isinstance(key, str) or not key.strip():
                raise ConfigurationError("explicit credential KEY is missing")
            if credentials.get("OPENAI_API_KEY"):
                raise ConfigurationError("explicit credential file has conflicting auth")
            endpoint = validate_base_url(api_url.strip(), allow_remote_proxy)
            redactor.register(endpoint)
            return ClientConfig(
                endpoint_url=endpoint,
                bearer_token=key.strip(),
                mode="explicit",
                wire_api="responses",
                redactor=redactor,
                sensitive_values=redactor.values,
                secret_values=(key.strip(),),
            )

        home = Path(
            codex_home
            or environment.get("CODEX_HOME")
            or Path.home() / ".codex"
        )
        raw_config = _load_toml(home / "config.toml", redactor)
        config = _active_codex_config(raw_config)
        provider_id = str(config.get("model_provider") or "openai")
        providers = config.get("model_providers") or {}
        active_provider = (
            providers.get(provider_id, {})
            if isinstance(providers, dict)
            else {}
        )
        redactor.register(active_provider)
        redactor.register(config.get("openai_base_url"))
        _, provider, base_url = _provider_settings(config)
        redactor.register(base_url)
        _reject_conflicting_provider_auth(provider)
        environment_key = ""
        if provider.get("env_key") == "OPENAI_API_KEY":
            environment_key = str(environment.get("OPENAI_API_KEY") or "").strip()
            redactor.register(environment_key)
        auth_path = home / "auth.json"
        credentials = (
            _load_json(auth_path, redactor) if auth_path.is_file() else {}
        )
        auth_key = str(credentials.get("OPENAI_API_KEY") or "").strip()
        if environment_key and auth_key and environment_key != auth_key:
            raise ConfigurationError("conflicting OPENAI_API_KEY values")
        key = environment_key or auth_key
        if not key:
            raise ConfigurationError("Codex OPENAI_API_KEY is missing")
        if credentials.get("KEY"):
            raise ConfigurationError("Codex auth store has conflicting auth")
        endpoint = validate_base_url(base_url, allow_remote_proxy)
        redactor.register(endpoint)
        return ClientConfig(
            endpoint_url=endpoint,
            bearer_token=key.strip(),
            mode="codex-fallback",
            wire_api="responses",
            redactor=redactor,
            sensitive_values=redactor.values,
            secret_values=(key.strip(),),
        )
    except ConfigurationError as exc:
        raise ConfigurationError(redactor.redact(exc)) from None


def extract_response_text(payload: dict[str, Any]) -> str:
    """Extract all assistant output_text parts from a Responses payload."""
    texts = []
    for item in payload.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if not texts and isinstance(payload.get("output_text"), str):
        texts.append(payload["output_text"])
    if not texts:
        raise RuntimeError("Responses payload did not contain output text")
    return "\n".join(texts)


def _extract_json(text: str) -> Any:
    candidate = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", candidate, re.DOTALL)
    if fenced:
        candidate = fenced.group(1)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            return json.loads(candidate[start : end + 1])
        raise


class ResponsesClient:
    """Non-streaming Responses-only JSON client with bounded retries."""

    def __init__(
        self,
        config: ClientConfig,
        *,
        opener=None,
        timeout: float = 60.0,
        network_retries: int = 2,
        repair_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if config.wire_api != "responses":
            raise ConfigurationError("Responses wire API is required")
        self._config = config
        self._opener = opener or build_opener(NoRedirectHandler())
        self._timeout = timeout
        self._network_retries = max(0, min(network_retries, 4))
        self._repair_retries = max(0, min(repair_retries, 2))
        self._sleep = sleep

    def create_response(self, prompt: str, *, model: str = MODEL) -> dict[str, Any]:
        body = json.dumps(
            {
                "model": model,
                "input": prompt,
                "store": False,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        request = Request(
            self._config.endpoint_url,
            data=body,
            headers={
                "Authorization": f"Bearer {self._config.bearer_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        for attempt in range(self._network_retries + 1):
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise RuntimeError("Responses payload exceeded size limit")
                    payload = json.loads(raw.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise RuntimeError("Responses payload must be a JSON object")
                    return payload
            except HTTPError as exc:
                retryable = exc.code == 429 or 500 <= exc.code < 600
                if not retryable or attempt >= self._network_retries:
                    raise RuntimeError(f"Responses request failed ({exc.code})") from None
            except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                if attempt >= self._network_retries:
                    safe = self._config.redactor.redact(exc)
                    raise RuntimeError(
                        f"Responses request failed: {safe}"
                    ) from None
            if attempt < self._network_retries:
                self._sleep(min(2**attempt, 2))
        raise RuntimeError("Responses request failed")

    def generate_json(
        self,
        prompt: str,
        *,
        validator: Callable[[Any], list[str]] | None = None,
        model: str = MODEL,
    ) -> Any:
        """Generate JSON and make at most two schema-repair requests."""
        current_prompt = prompt
        for attempt in range(self._repair_retries + 1):
            payload = self.create_response(current_prompt, model=model)
            text = extract_response_text(payload)
            errors: list[str]
            try:
                value = _extract_json(text)
                errors = list(validator(value) if validator else [])
            except (json.JSONDecodeError, TypeError, ValueError):
                value = None
                errors = ["返回内容不是有效 JSON"]
            if not errors:
                return value
            if attempt >= self._repair_retries:
                break
            current_prompt = (
                "修复上一份元数据 JSON。只返回完整 JSON，不要解释。\n"
                f"验证问题：{json.dumps(errors, ensure_ascii=False)}\n"
                f"原始要求：{prompt}\n"
                f"待修复内容：{text}"
            )
        raise RuntimeError("model metadata failed validation after repair retries")
