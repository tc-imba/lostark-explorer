import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import tools.story_generation.client as client_module
from tools.story_generation.client import (
    ConfigurationError,
    NoRedirectHandler,
    ResponsesClient,
    extract_response_text,
    resolve_client_config,
    validate_base_url,
)
from tools.story_generation.export import SecretLeakError, scan_for_secrets
from tools.story_generation.prompts import (
    ADAPTATION_POLICY_VERSION,
    build_editorial_prompt,
    editorial_source_digest,
    validate_editorial_metadata,
)


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.headers = {"content-type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, limit=-1):
        return json.dumps(self.payload).encode("utf-8")


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout):
        self.requests.append(request)
        self.timeouts.append(timeout)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return FakeResponse(outcome)


def response_with_text(text):
    return {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
    }


class ClientConfigurationTests(unittest.TestCase):
    def test_secret_values_only_include_the_exact_bearer_token(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            auth = root / "auth.json"
            auth.write_text(
                '{"KEY":"super-secret-token-123456"}',
                encoding="utf-8",
            )
            config = resolve_client_config(
                env={"API_URL": "https://proxy.example/v1"},
                auth_file=auth,
                allow_remote_proxy=True,
            )
            audit = root / "audit-report.json"
            audit.write_text(
                '{"diagnosticHost":"proxy.example"}',
                encoding="utf-8",
            )
            scan_for_secrets(
                [audit],
                registered_values=config.secret_values,
            )
            audit.write_text(
                '{"leak":"super-secret-token-123456"}',
                encoding="utf-8",
            )
            with self.assertRaises(SecretLeakError):
                scan_for_secrets(
                    [audit],
                    registered_values=config.secret_values,
                )

        self.assertIn("proxy.example", config.sensitive_values)
        self.assertEqual(
            ("super-secret-token-123456",),
            config.secret_values,
        )

    def test_explicit_api_url_and_key_take_precedence_without_loading_codex(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            auth = root / "auth.json"
            auth.write_text('{"KEY":"explicit-secret"}', encoding="utf-8")
            config = resolve_client_config(
                env={"API_URL": "http://127.0.0.1:8080/proxy/v1"},
                auth_file=auth,
                codex_home=root / "missing-codex",
            )
        self.assertEqual("explicit", config.mode)
        self.assertEqual(
            "http://127.0.0.1:8080/proxy/v1/responses",
            config.endpoint_url,
        )
        self.assertEqual("responses", config.wire_api)
        self.assertEqual("explicit-secret", config.bearer_token)

    def test_partial_explicit_configuration_fails_closed_and_redacts_loaded_values(self):
        with self.assertRaises(ConfigurationError) as caught:
            resolve_client_config(
                env={"API_URL": "https://proxy.example/secret-path"},
                auth_file=None,
                codex_home=Path("unused"),
                allow_remote_proxy=True,
            )
        self.assertNotIn("proxy.example", str(caught.exception))
        self.assertNotIn("secret-path", str(caught.exception))

    def test_explicit_auth_file_cannot_be_public_or_git_tracked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public_auth = root / "apps" / "story-explorer" / "public" / "auth.json"
            public_auth.parent.mkdir(parents=True)
            public_auth.write_text('{"KEY":"public-secret"}', encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                resolve_client_config(
                    env={"API_URL": "http://localhost:8080/v1"},
                    auth_file=public_auth,
                    codex_home=root / "codex",
                )

            repo = root / "repo"
            repo.mkdir()
            tracked_auth = repo / "auth.json"
            tracked_auth.write_text('{"KEY":"tracked-secret"}', encoding="utf-8")
            import subprocess

            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "add", "auth.json"], cwd=repo, check=True)
            with self.assertRaises(ConfigurationError):
                resolve_client_config(
                    env={"API_URL": "http://localhost:8080/v1"},
                    auth_file=tracked_auth,
                    codex_home=root / "codex",
                )

    def test_codex_fallback_uses_active_provider_base_url_and_openai_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model_provider = "cliproxy"\n'
                '[model_providers.cliproxy]\n'
                'base_url = "http://localhost:9090/custom/v1"\n'
                'wire_api = "responses"\n',
                encoding="utf-8",
            )
            (home / "auth.json").write_text(
                '{"OPENAI_API_KEY":"fallback-secret"}',
                encoding="utf-8",
            )
            config = resolve_client_config(env={}, auth_file=None, codex_home=home)
        self.assertEqual("codex-fallback", config.mode)
        self.assertEqual(
            "http://localhost:9090/custom/v1/responses",
            config.endpoint_url,
        )
        self.assertEqual("fallback-secret", config.bearer_token)

    def test_builtin_openai_provider_uses_openai_base_url(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model_provider = "openai"\n'
                'openai_base_url = "https://api.example/v1"\n',
                encoding="utf-8",
            )
            (home / "auth.json").write_text(
                '{"OPENAI_API_KEY":"fallback-secret"}',
                encoding="utf-8",
            )
            config = resolve_client_config(
                env={},
                auth_file=None,
                codex_home=home,
                allow_remote_proxy=True,
            )
        self.assertEqual("https://api.example/v1/responses", config.endpoint_url)

    def test_conflicting_auth_or_non_responses_wire_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model_provider = "proxy"\n'
                '[model_providers.proxy]\n'
                'base_url = "http://localhost:8080/v1"\n'
                'wire_api = "chat"\n',
                encoding="utf-8",
            )
            (home / "auth.json").write_text(
                '{"OPENAI_API_KEY":"secret","KEY":"conflict"}',
                encoding="utf-8",
            )
            with self.assertRaises(ConfigurationError) as caught:
                resolve_client_config(env={}, auth_file=None, codex_home=home)
        message = str(caught.exception)
        self.assertNotIn("secret", message)
        self.assertNotIn("conflict", message)

    def test_url_rules_require_https_for_remote_and_allow_loopback_http(self):
        self.assertEqual(
            "http://127.0.0.1:8080/v1/responses",
            validate_base_url("http://127.0.0.1:8080/v1", False),
        )
        with self.assertRaises(ConfigurationError):
            validate_base_url("http://proxy.example/v1", True)
        with self.assertRaises(ConfigurationError):
            validate_base_url("https://proxy.example/v1", False)
        with self.assertRaises(ConfigurationError):
            validate_base_url("https://user@proxy.example/v1", True)
        with self.assertRaises(ConfigurationError):
            validate_base_url("https://proxy.example/v1?token=x", True)
        self.assertEqual(
            "https://proxy.example/base/v1/responses",
            validate_base_url(
                "https://proxy.example/base/v1/",
                allow_remote_proxy=True,
            ),
        )
        self.assertEqual(
            "https://proxy.example/base/v1/responses",
            validate_base_url(
                "https://proxy.example/base/v1/responses",
                allow_remote_proxy=True,
            ),
        )

    def test_codex_env_key_openai_api_key_is_supported_and_registered(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model_provider = "proxy"\n'
                '[model_providers.proxy]\n'
                'name = "Sensitive Provider"\n'
                'base_url = "http://localhost:8080/v1/responses"\n'
                'wire_api = "responses"\n'
                'env_key = "OPENAI_API_KEY"\n',
                encoding="utf-8",
            )
            config = resolve_client_config(
                env={"OPENAI_API_KEY": "environment-secret"},
                codex_home=home,
            )
        self.assertEqual("environment-secret", config.bearer_token)
        self.assertEqual(
            "http://localhost:8080/v1/responses", config.endpoint_url
        )
        self.assertIn("environment-secret", config.sensitive_values)
        self.assertIn("Sensitive Provider", config.sensitive_values)
        self.assertIn("responses", config.sensitive_values)
        self.assertIn("OPENAI_API_KEY", config.sensitive_values)
        self.assertIn("http://localhost:8080/v1/responses", config.sensitive_values)

    def test_active_provider_values_are_canaries_but_global_model_is_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "codex"
            home.mkdir()
            (home / "config.toml").write_text(
                'model = "gpt-5.6-sol"\n'
                'model_provider = "proxy"\n'
                'trust_level = "trusted"\n'
                '[model_providers.proxy]\n'
                'name = "Friendly Proxy"\n'
                'base_url = "http://localhost:8080/v1/responses"\n'
                'wire_api = "responses"\n'
                'env_key = "OPENAI_API_KEY"\n'
                'setup_instructions = "Run friendly proxy setup"\n'
                'retry_policy = "bounded-provider-retry"\n'
                'transport = "provider-http2-transport"\n',
                encoding="utf-8",
            )
            config = resolve_client_config(
                env={"OPENAI_API_KEY": "environment-secret"},
                codex_home=home,
            )
            audit = root / "audit-report.json"
            audit.write_text(
                json.dumps(
                    {
                        "model": "gpt-5.6-sol",
                        "trustLevel": "trusted",
                    }
                ),
                encoding="utf-8",
            )
            scan_for_secrets(
                [audit],
                registered_values=config.sensitive_values,
            )
            self.assertNotIn("gpt-5.6-sol", config.sensitive_values)
            self.assertNotIn("trusted", config.sensitive_values)
            provider_canaries = (
                "Friendly Proxy",
                "http://localhost:8080/v1/responses",
                "responses",
                "OPENAI_API_KEY",
                "Run friendly proxy setup",
                "bounded-provider-retry",
                "provider-http2-transport",
                "environment-secret",
            )
            for index, canary in enumerate(provider_canaries):
                candidate = root / f"candidate-{index}.txt"
                candidate.write_text(canary, encoding="utf-8")
                with self.subTest(canary=index):
                    with self.assertRaises(SecretLeakError):
                        scan_for_secrets(
                            [candidate],
                            registered_values=config.sensitive_values,
                        )

            (home / "config.toml").write_text(
                'model = "gpt-5.6-sol"\n'
                'model_provider = "proxy"\n'
                '[model_providers.proxy]\n'
                'name = "Private Provider Name"\n'
                'base_url = "http://localhost:8080/private/v1"\n'
                'wire_api = "responses"\n'
                'env_key = "OPENAI_API_KEY"\n'
                'setup_instructions = "Private setup instructions"\n'
                'http_headers = { Authorization = "Bearer provider-header-secret" }\n'
                'query_params = { api_key = "provider-query-secret" }\n'
                'auth = "provider-auth-secret"\n'
                'command = ["proxy-helper.exe", "--token=provider-command-secret"]\n',
                encoding="utf-8",
            )

            def reveal_provider_values(provider):
                raise ConfigurationError(
                    " | ".join(
                        (
                            provider["name"],
                            provider["base_url"],
                            provider["wire_api"],
                            provider["env_key"],
                            provider["setup_instructions"],
                            provider["http_headers"]["Authorization"],
                            provider["query_params"]["api_key"],
                            provider["auth"],
                            *provider["command"],
                        )
                    )
                )

            with patch.object(
                client_module,
                "_reject_conflicting_provider_auth",
                side_effect=reveal_provider_values,
            ):
                with self.assertRaises(ConfigurationError) as caught:
                    resolve_client_config(
                        env={"OPENAI_API_KEY": "environment-secret"},
                        codex_home=home,
                    )
            message = str(caught.exception)
            for private_value in (
                "Private Provider Name",
                "localhost:8080",
                "responses",
                "OPENAI_API_KEY",
                "Private setup instructions",
                "provider-header-secret",
                "provider-query-secret",
                "provider-auth-secret",
                "proxy-helper.exe",
                "provider-command-secret",
            ):
                self.assertNotIn(private_value, message)

    def test_conflicting_openai_base_url_and_provider_base_url_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model_provider = "openai"\n'
                'openai_base_url = "https://one.example/v1"\n'
                '[model_providers.openai]\n'
                'base_url = "https://two.example/v1"\n',
                encoding="utf-8",
            )
            (home / "auth.json").write_text(
                '{"OPENAI_API_KEY":"fallback-secret"}',
                encoding="utf-8",
            )
            with self.assertRaises(ConfigurationError) as caught:
                resolve_client_config(
                    env={},
                    codex_home=home,
                    allow_remote_proxy=True,
                )
        self.assertNotIn("one.example", str(caught.exception))
        self.assertNotIn("two.example", str(caught.exception))

    def test_redirect_handler_rejects_redirects(self):
        handler = NoRedirectHandler()
        self.assertIsNone(
            handler.redirect_request(
                object(), object(), 302, "Found", {}, "https://elsewhere.example"
            )
        )


class ResponsesWireTests(unittest.TestCase):
    def config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            auth = root / "auth.json"
            auth.write_text('{"KEY":"wire-secret"}', encoding="utf-8")
            return resolve_client_config(
                env={"API_URL": "http://localhost:8080/base/v1"},
                auth_file=auth,
                codex_home=root / "codex",
            )

    def test_extracts_all_output_text_parts(self):
        payload = {
            "output": [
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": "第一"},
                        {"type": "output_text", "text": "第二"},
                    ],
                }
            ]
        }
        self.assertEqual("第一\n第二", extract_response_text(payload))

    def test_posts_responses_payload_store_false_with_timeout(self):
        opener = FakeOpener([response_with_text('{"ok":true}')])
        client = ResponsesClient(self.config(), opener=opener, timeout=12.5)
        payload = client.create_response("只返回 JSON")
        self.assertEqual('{"ok":true}', extract_response_text(payload))
        request = opener.requests[0]
        body = json.loads(request.data)
        self.assertEqual("POST", request.method)
        self.assertEqual("gpt-5.6-sol", body["model"])
        self.assertEqual("只返回 JSON", body["input"])
        self.assertIs(False, body["store"])
        self.assertEqual("Bearer wire-secret", request.get_header("Authorization"))
        self.assertEqual([12.5], opener.timeouts)

    def test_every_responses_request_sends_stable_non_secret_user_agent(self):
        opener = FakeOpener([response_with_text("{}")] * 3)
        client = ResponsesClient(self.config(), opener=opener)
        with self.assertRaises(RuntimeError):
            client.generate_json(
                "metadata",
                validator=lambda value: ["repair required"],
            )
        self.assertEqual(3, len(opener.requests))
        for request in opener.requests:
            headers = {
                name.casefold(): value
                for name, value in request.header_items()
            }
            user_agent = headers["user-agent"]
            self.assertEqual("codex-cli/0.145.0", user_agent)
            self.assertNotIn("wire-secret", user_agent)
            self.assertNotIn("localhost", user_agent)

    def test_transport_errors_do_not_leak_secret_or_endpoint(self):
        opener = FakeOpener([URLError("wire-secret at /base/v1")])
        client = ResponsesClient(self.config(), opener=opener, network_retries=0)
        with self.assertRaises(RuntimeError) as caught:
            client.create_response("probe")
        message = str(caught.exception)
        self.assertNotIn("wire-secret", message)
        self.assertNotIn("/base/v1", message)

    def test_json_generation_uses_at_most_two_repair_retries(self):
        opener = FakeOpener(
            [
                response_with_text("not json"),
                response_with_text('{"titleZh":""}'),
                response_with_text(
                    json.dumps(
                        {
                            "titleZh": "标题",
                            "synopsisFacts": [
                                {
                                    "textZh": "梗概",
                                    "evidenceIds": ["Q1:summary:0001"],
                                    "questIds": [1],
                                }
                            ],
                            "sceneHeadings": {"1": "第一幕"},
                            "orderingNotes": [],
                            "characterProposals": [],
                            "metadataAudit": {
                                "sourceDigest": "source",
                                "policyVersion": ADAPTATION_POLICY_VERSION,
                                "checks": {
                                    "synopsisFacts": True,
                                    "characterProposals": True,
                                    "adaptationPolicy": True,
                                },
                                "findings": [],
                            },
                        },
                        ensure_ascii=False,
                    )
                ),
            ]
        )
        client = ResponsesClient(self.config(), opener=opener)
        result = client.generate_json(
            "metadata",
            validator=lambda value: validate_editorial_metadata(
                value,
                {1},
                evidence_index={
                    "Q1:summary:0001": {
                        "questId": 1,
                        "kind": "summary",
                    }
                },
                source_digest="source",
            ),
        )
        self.assertEqual("标题", result["titleZh"])
        self.assertEqual(3, len(opener.requests))
        repair_body = json.loads(opener.requests[1].data)
        self.assertIn("修复", repair_body["input"])

    def test_json_generation_fails_after_two_repairs(self):
        opener = FakeOpener([response_with_text("bad")] * 3)
        client = ResponsesClient(self.config(), opener=opener)
        with self.assertRaises(RuntimeError):
            client.generate_json("metadata", validator=lambda value: [])
        self.assertEqual(3, len(opener.requests))


class PromptTests(unittest.TestCase):
    def test_editorial_prompt_limits_model_to_cited_metadata(self):
        storyline = {"storylineId": "1", "questIds": [1]}
        quests = [
            {
                "questId": 1,
                "title": "开始",
                "evidence": [
                    {
                        "evidenceId": "Q1:storyNode:0001",
                        "kind": "storyNode",
                        "normalizedChinese": "前往村庄",
                    }
                ],
            }
        ]
        prompt = build_editorial_prompt(storyline, quests)
        self.assertIn("titleZh", prompt)
        self.assertIn("sceneHeadings", prompt)
        self.assertIn("characterProposals", prompt)
        self.assertIn("synopsisFacts", prompt)
        self.assertIn("metadataAudit", prompt)
        self.assertIn(editorial_source_digest(storyline, quests), prompt)
        self.assertIn("不得改写或删除确定性剧本块", prompt)
        self.assertNotIn("wire-secret", prompt)

    def test_metadata_validation_binds_synopsis_character_and_audit_to_evidence(self):
        evidence_index = {
            "Q1:summary:0001": {"questId": 1, "kind": "summary"},
            "Q1:dialogue:0001": {"questId": 1, "kind": "dialogue"},
        }
        value = {
            "titleZh": "标题",
            "synopsisFacts": [
                {
                    "textZh": "村庄受到威胁",
                    "evidenceIds": ["Q1:summary:0001"],
                    "questIds": [1],
                }
            ],
            "sceneHeadings": {"1": "第一幕"},
            "orderingNotes": [],
            "characterProposals": [
                {
                    "displayName": "守卫（推断）",
                    "status": "inferred",
                    "confidence": 0.8,
                    "evidenceIds": ["Q1:dialogue:0001"],
                    "rationaleZh": "来源支持。",
                }
            ],
            "metadataAudit": {
                "sourceDigest": "source",
                "policyVersion": ADAPTATION_POLICY_VERSION,
                "checks": {
                    "synopsisFacts": True,
                    "characterProposals": True,
                    "adaptationPolicy": True,
                },
                "findings": [],
            },
        }
        self.assertEqual(
            [],
            validate_editorial_metadata(
                value,
                {1},
                evidence_index=evidence_index,
                source_digest="source",
            ),
        )
        invalid = json.loads(json.dumps(value, ensure_ascii=False))
        invalid["synopsisFacts"][0]["evidenceIds"] = ["Q1:missing:0001"]
        invalid["characterProposals"][0]["evidenceIds"] = [
            "Q1:summary:0001"
        ]
        invalid["metadataAudit"]["sourceDigest"] = "wrong"
        errors = validate_editorial_metadata(
            invalid,
            {1},
            evidence_index=evidence_index,
            source_digest="source",
        )
        self.assertGreaterEqual(len(errors), 3)

    def test_metadata_audit_findings_are_typed_and_evidence_bound(self):
        evidence_index = {
            "Q1:summary:0001": {"questId": 1, "kind": "summary"},
        }
        value = {
            "titleZh": "标题",
            "synopsisFacts": [
                {
                    "textZh": "村庄受到威胁",
                    "evidenceIds": ["Q1:summary:0001"],
                    "questIds": [1],
                }
            ],
            "sceneHeadings": {"1": "第一幕"},
            "orderingNotes": [],
            "characterProposals": [],
            "metadataAudit": {
                "sourceDigest": "source",
                "policyVersion": ADAPTATION_POLICY_VERSION,
                "checks": {
                    "synopsisFacts": True,
                    "characterProposals": True,
                    "adaptationPolicy": True,
                },
                "findings": [
                    {
                        "code": "ADAPTATION_NOTE",
                        "severity": "warning",
                        "messageZh": "保留来源措辞。",
                        "evidenceIds": ["Q1:summary:0001"],
                        "questIds": [1],
                    }
                ],
            },
        }
        self.assertEqual(
            [],
            validate_editorial_metadata(
                value,
                {1},
                evidence_index=evidence_index,
                source_digest="source",
            ),
        )
        value["metadataAudit"]["findings"][0].pop("messageZh")
        self.assertIn(
            "metadata audit findings are invalid",
            validate_editorial_metadata(
                value,
                {1},
                evidence_index=evidence_index,
                source_digest="source",
            ),
        )


if __name__ == "__main__":
    unittest.main()
