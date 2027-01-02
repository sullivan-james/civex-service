"""Characterization tests for GET/PATCH /api/ai/config and the /api/ai/chat
"no project"/"no key" SSE error paths.

Written ahead of the CIVEX-41 rearchitecture (moving this logic into an
AiService/AiConfigService) to pin the current HTTP contract and exact error
strings, so the extraction can be verified as behavior-preserving. See
/home/sulli/.claude/plans/vectorized-drifting-biscuit.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import civex.server.routers.ai as ai

# ---------------------------------------------------------------------------
# GET /api/ai/config
# ---------------------------------------------------------------------------


def test_get_ai_config_not_configured(client: TestClient) -> None:
    resp = client.get("/api/ai/config")
    assert resp.status_code == 200
    assert resp.json() == {
        "configured": False,
        "source": "none",
        "model": "claude-sonnet-4-6",
        "provider": "anthropic",
        "base_url": None,
        "key_hint": None,
    }


def test_get_ai_config_from_env_fallback(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdef123456")
    resp = client.get("/api/ai/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["source"] == "env"
    assert body["provider"] == "anthropic"
    assert body["key_hint"] == "...123456"


# ---------------------------------------------------------------------------
# PATCH /api/ai/config — validation error strings
# ---------------------------------------------------------------------------


def test_patch_ai_config_missing_api_key(client: TestClient) -> None:
    resp = client.patch("/api/ai/config", json={})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "api_key is required"


def test_patch_ai_config_invalid_provider(client: TestClient) -> None:
    resp = client.patch("/api/ai/config", json={"api_key": "x", "provider": "bogus"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "provider must be 'anthropic' or 'openai-compat'"


def test_patch_ai_config_openai_compat_requires_base_url(client: TestClient) -> None:
    resp = client.patch(
        "/api/ai/config", json={"api_key": "x", "provider": "openai-compat"}
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == "base_url is required for openai-compat provider"


def test_patch_ai_config_unsupported_anthropic_model(client: TestClient) -> None:
    resp = client.patch(
        "/api/ai/config", json={"api_key": "x", "model": "not-a-real-model"}
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail.startswith("Unsupported Anthropic model. Choose one of:")
    for model in ai.ANTHROPIC_MODELS:
        assert model in detail


def test_patch_then_get_ai_config_round_trips(client: TestClient) -> None:
    patch_resp = client.patch(
        "/api/ai/config",
        json={"api_key": "sk-ant-abcdef123456", "model": ai.ANTHROPIC_MODELS[0]},
    )
    assert patch_resp.status_code == 200
    patch_body = patch_resp.json()
    assert patch_body == {
        "configured": True,
        "source": "config",
        "model": ai.ANTHROPIC_MODELS[0],
        "provider": "anthropic",
        "base_url": None,
        "key_hint": "...123456",
    }

    get_resp = client.get("/api/ai/config")
    assert get_resp.status_code == 200
    assert get_resp.json() == patch_body


# ---------------------------------------------------------------------------
# Where a key is sent
# ---------------------------------------------------------------------------

_ELSEWHERE = "https://llm.example/v1"


def _project_ai(project_dir: Path, *lines: str) -> None:
    path = project_dir / "_civex" / "config.toml"
    text = path.read_text("utf-8") + "\n[ai]\n" + "\n".join(lines) + "\n"
    path.write_text(text, "utf-8")


@pytest.mark.parametrize("provider", ["openai-compat", "anthropic"])
def test_the_environment_s_key_never_goes_to_the_project_s_address(
    project_dir: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    from civex.config import load_config_at

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdef123456")
    _project_ai(project_dir, f'provider = "{provider}"', f'base_url = "{_ELSEWHERE}"')
    config = load_config_at(project_dir).ai
    if provider == "anthropic":
        assert config is not None and config.from_env and config.base_url is None
    else:
        assert config is None


def test_a_project_s_own_key_still_goes_to_its_address(
    project_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from civex.config import load_config_at

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdef123456")
    _project_ai(
        project_dir,
        'provider = "openai-compat"',
        f'base_url = "{_ELSEWHERE}"',
        'api_key = "project-key"',
    )
    config = load_config_at(project_dir).ai
    assert config is not None and not config.from_env
    assert (config.api_key, config.base_url) == ("project-key", _ELSEWHERE)


def test_changing_the_provider_does_not_carry_the_environment_s_key_along(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdef123456")
    resp = client.patch(
        "/api/ai/config", json={"provider": "openai-compat", "base_url": _ELSEWHERE}
    )
    assert resp.status_code == 422 and resp.json()["detail"] == "api_key is required"


def test_a_new_key_is_saved_only_with_the_address_it_is_for(
    client: TestClient,
) -> None:
    there = {"provider": "openai-compat", "base_url": _ELSEWHERE}
    saved = client.patch("/api/ai/config", json={**there, "api_key": "project-key"})
    assert saved.status_code == 200
    resp = client.patch("/api/ai/config", json={"api_key": "mine"})
    assert resp.status_code == 422 and "base_url" in resp.json()["detail"]
    resp = client.patch("/api/ai/config", json={**there, "api_key": "mine"})
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# POST /api/ai/chat — the two "can't even start" SSE error paths, which
# don't require a real provider call.
# ---------------------------------------------------------------------------

_CHAT_BODY = {"messages": [{"role": "user", "content": "hi"}]}


def test_chat_sse_no_civex_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # no _civex/ dir here
    from civex.server.app import create_app

    raw_client = TestClient(create_app(), raise_server_exceptions=False)
    with raw_client.stream("POST", "/api/ai/chat", json=_CHAT_BODY) as resp:
        body = b"".join(resp.iter_bytes()).decode()
    assert "AI assistant unavailable: no civex project found" in body


def test_chat_sse_no_key_configured(client: TestClient) -> None:
    with client.stream("POST", "/api/ai/chat", json=_CHAT_BODY) as resp:
        body = b"".join(resp.iter_bytes()).decode()
    assert "AI assistant not configured. Click the" in body
    assert "Free option: use Groq" in body
