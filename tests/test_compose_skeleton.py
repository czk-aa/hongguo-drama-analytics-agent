"""docker-compose 骨架校验（本机无 Docker 时的替代门禁）。

M0 阶段 Docker 未必可用，但编排文件写错的代价很高（等到 M1 才发现起不来）。
这里用静态校验提前拦住四类常见错误：
  1. 语法/结构错误
  2. 关键服务缺健康检查（会导致 depends_on: service_healthy 永久等待）
  3. bind mount 指向不存在的本地路径（Docker 会静默创建空目录，最难排查）
  4. 宿主机端口冲突（本项目 ClickHouse 与 MinIO 都默认 9000，必须显式避开）
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_PATH = ROOT / "docker-compose.yml"
ENV_EXAMPLE = ROOT / ".env.example"

CORE_SERVICES = {"kafka", "minio", "clickhouse", "postgres", "redis", "airflow"}
INIT_SERVICES = {"kafka-init", "minio-init"}
HEALTHCHECK_REQUIRED = {"kafka", "minio", "clickhouse", "postgres", "redis", "airflow"}

VAR_WITH_DEFAULT = re.compile(r"\$\{([A-Z0-9_]+):-")
VAR_NO_DEFAULT = re.compile(r"\$\{([A-Z0-9_]+)\}")


@pytest.fixture(scope="module")
def compose() -> dict:
    assert COMPOSE_PATH.exists(), "缺少 docker-compose.yml"
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def _resolve(value: str) -> str:
    return VAR_WITH_DEFAULT.sub(lambda m: f"{m.group(1)}_DEFAULT", value)


def test_compose_parses(compose: dict) -> None:
    assert compose.get("services"), "services 为空"


def test_expected_services_present(compose: dict) -> None:
    services = set(compose["services"])
    assert CORE_SERVICES <= services, f"缺少核心服务: {sorted(CORE_SERVICES - services)}"
    assert INIT_SERVICES <= services, f"缺少初始化服务: {sorted(INIT_SERVICES - services)}"


def test_all_services_have_image_and_network(compose: dict) -> None:
    for name, svc in compose["services"].items():
        assert svc.get("image"), f"{name} 未指定 image"
        assert svc.get("networks"), f"{name} 未加入任何网络"


def test_services_that_are_depended_on_have_healthcheck(compose: dict) -> None:
    """depends_on 用 service_healthy 时，被依赖方必须有 healthcheck，否则会卡死。"""
    for name, svc in compose["services"].items():
        for dep, cond in (svc.get("depends_on") or {}).items():
            if cond.get("condition") == "service_healthy":
                assert "healthcheck" in compose["services"][dep], (
                    f"{name} 依赖 {dep} 的健康状态，但 {dep} 没有 healthcheck"
                )
    for name in HEALTHCHECK_REQUIRED:
        assert "healthcheck" in compose["services"][name], f"{name} 缺少 healthcheck"


def test_bind_mounts_exist(compose: dict) -> None:
    missing: list[str] = []
    for name, svc in compose["services"].items():
        for mount in svc.get("volumes") or []:
            if not isinstance(mount, str) or ":" not in mount:
                continue
            host = mount.split(":")[0]
            if not host.startswith("."):
                continue  # 命名卷
            if not (ROOT / host).exists():
                missing.append(f"{name}: {host}")
    assert missing == [], f"bind mount 的宿主机路径不存在（Docker 会静默建成空目录）: {missing}"


def test_named_volumes_declared(compose: dict) -> None:
    declared = set((compose.get("volumes") or {}).keys())
    used: set[str] = set()
    for svc in compose["services"].values():
        for mount in svc.get("volumes") or []:
            if isinstance(mount, str) and ":" in mount:
                src = mount.split(":")[0]
                if not src.startswith("."):
                    used.add(src)
    assert used <= declared, f"未在顶层 volumes 声明的命名卷: {sorted(used - declared)}"


def test_host_ports_do_not_collide(compose: dict) -> None:
    seen: dict[str, str] = {}
    for name, svc in compose["services"].items():
        for mapping in svc.get("ports") or []:
            host_port = _resolve(str(mapping)).split(":")[0]
            assert host_port not in seen, (
                f"宿主机端口 {host_port} 被 {seen[host_port]} 与 {name} 同时占用"
            )
            seen[host_port] = name


def test_clickhouse_native_port_avoids_minio_default(compose: dict) -> None:
    """ClickHouse 容器内 9000 与 MinIO 默认 9000 冲突，宿主机映射必须是 9009。"""
    ports = [str(p) for p in compose["services"]["clickhouse"]["ports"]]
    assert any(p.startswith("${CLICKHOUSE_NATIVE_PORT:-9009}:9000") for p in ports), ports


def test_env_placeholders_without_default_are_documented(compose: dict) -> None:
    text = COMPOSE_PATH.read_text(encoding="utf-8")
    used = set(VAR_NO_DEFAULT.findall(text)) - set(VAR_WITH_DEFAULT.findall(text))
    if not used:
        return
    documented = {
        line.split("=", 1)[0].strip()
        for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.strip().startswith("#")
    }
    assert used <= documented, f".env.example 缺少变量: {sorted(used - documented)}"


def test_env_example_is_referenced_by_compose() -> None:
    """.env.example 中声明的业务变量应能在 compose 里找到，避免文档与编排脱节。"""
    text = COMPOSE_PATH.read_text(encoding="utf-8")
    keys = [
        line.split("=", 1)[0].strip()
        for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.strip().startswith("#")
    ]
    # 应用侧连接串与模型密钥是给 Spark/Python/Agent 用的，不要求出现在 compose 中
    compose_keys = {
        k for k in keys if not k.startswith(("S3_", "PG_DSN", "CLICKHOUSE_URL", "DEEPSEEK_"))
    }
    unused = sorted(k for k in compose_keys if k not in text)
    assert unused == [], f".env.example 中这些变量未被 compose 使用: {unused}"
