"""LLM 配置加载测试：.env 是兜底，不能覆盖真实环境变量，也不该把密钥写进代码。"""

from __future__ import annotations

import os

from agent.llm import DeepSeekLLM, get_llm, load_env_file


def test_load_env_file_reads_pairs(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    env = tmp_path / ".env"
    env.write_text(
        '# 注释行应被忽略\nDEEPSEEK_API_KEY="sk-test"\n\nDEEPSEEK_BASE_URL=https://example.com\n',
        encoding="utf-8",
    )

    loaded = load_env_file(env)

    assert loaded == {
        "DEEPSEEK_API_KEY": "sk-test",
        "DEEPSEEK_BASE_URL": "https://example.com",
    }
    assert os.environ["DEEPSEEK_API_KEY"] == "sk-test"


def test_load_env_file_does_not_override_real_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    env = tmp_path / ".env"
    env.write_text("DEEPSEEK_API_KEY=from-file\n", encoding="utf-8")

    assert load_env_file(env) == {}
    assert os.environ["DEEPSEEK_API_KEY"] == "from-env"


def test_load_env_file_missing_is_noop(tmp_path) -> None:
    assert load_env_file(tmp_path / "missing.env") == {}


def test_deepseek_llm_falls_back_to_env_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("agent.llm.ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    (tmp_path / ".env").write_text("DEEPSEEK_API_KEY=sk-from-file\n", encoding="utf-8")

    llm = DeepSeekLLM()

    assert llm.api_key == "sk-from-file"
    assert llm.base_url == "https://api.deepseek.com"


def test_get_llm_returns_none_without_key(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("agent.llm.ENV_FILE", tmp_path / "missing.env")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    assert get_llm() is None
