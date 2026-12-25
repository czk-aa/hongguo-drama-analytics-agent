# Windows 下的 Makefile 替代：pwsh scripts/dev.ps1 <command>
# 用法示例：pwsh scripts/dev.ps1 up-core
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('up', 'up-core', 'down', 'clean', 'reset', 'ps', 'health', 'topics', 'gen', 'seed', 'rules', 'transform', 'gate', 'reconcile', 'lineage', 'bench', 'metrics', 'snapshot', 'snapshot-pack', 'snapshot-restore', 'lake-verify', 'bootstrap', 'ingest-sample', 'ingest-rehearsal', 'validate', 'ingest-templates', 'collect', 'agent', 'web', 'demo', 'eval', 'predict', 'anomaly', 'report', 'coverage', 'test', 'lint', 'ci')]
    [string]$Command,
    [string]$Question
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Compose {
    param([string[]]$Args)
    & docker compose @Args
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($Args -join ' ') 失败" }
}

switch ($Command) {
    'up' {
        if (-not (Test-Path '.env') -and (Test-Path '.env.example')) {
            Copy-Item '.env.example' '.env'
            Write-Host '已从 .env.example 生成 .env'
        }
        Invoke-Compose @('up', '-d')
        Write-Host 'Airflow: http://localhost:8080 (admin/admin)'
        Write-Host 'MinIO Console: http://localhost:9001'
    }
    'up-core' {
        if (-not (Test-Path '.env') -and (Test-Path '.env.example')) { Copy-Item '.env.example' '.env' }
        Invoke-Compose @('up', '-d', 'kafka', 'minio', 'clickhouse', 'postgres', 'redis', 'kafka-init', 'minio-init')
    }
    'down'    { Invoke-Compose @('down') }
    'clean'   { Invoke-Compose @('down', '-v'); Write-Host '数据卷已删除' }
    'reset'   {
        foreach ($path in @('data/lake', 'artifacts', 'reports')) {
            if (Test-Path $path) { Remove-Item $path -Recurse -Force }
        }
        Write-Host '本地数据湖、产物与报告已删除；执行 seed 重建'
    }
    'ps'      { Invoke-Compose @('ps') }
    'health'  { Invoke-Compose @('ps', '--format', 'table {{.Name}}\t{{.Status}}') }
    'topics'  {
        & docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list
    }
    'gen'       { & python -m datagen.cli gen --days 30 --users 300000 --dramas 800 --lake data/lake }
    'seed'      {
        & python -m datagen.cli gen --days 30 --users 300000 --dramas 800 --lake data/lake
        if ($LASTEXITCODE -ne 0) { throw '生成失败' }
        & python -m transform.cli run --lake data/lake
        if ($LASTEXITCODE -ne 0) { throw '分层加工失败' }
        & python -m transform.quality_cli gate --lake data/lake
        if ($LASTEXITCODE -ne 0) { throw '质量门禁失败' }
        Write-Host '数据已就绪，执行 demo 启动工作台'
    }
    'rules'     { & python -m datagen.cli rules --lake data/lake }
    'transform' { & python -m transform.cli run --lake data/lake }
    'gate'      { & python -m transform.quality_cli gate --lake data/lake }
    'reconcile' { & python -m transform.quality_cli reconcile --lake data/lake }
    'lineage'   { & python -m transform.quality_cli lineage --lake data/lake }
    'bench'     { & python scripts/bench_query.py --lake data/lake --runs 5 --out docs/perf.md }
    'metrics'   { & python -m semantic.cli --lake data/lake --date 2026-01-30 --start 2026-01-24 }
    'snapshot'  { & python scripts/metric_snapshot.py --lake data/lake }
    'snapshot-pack'    { & python scripts/lake_snapshot.py pack --lake data/lake --out artifacts/demo_lake.zip }
    'snapshot-restore' { & python scripts/lake_snapshot.py restore --lake data/lake --snapshot artifacts/demo_lake.zip }
    'lake-verify'      { & python scripts/lake_snapshot.py verify --lake data/lake }
    'bootstrap' {
        # 一条命令从零到可问：环境 -> 数据 -> 自检 -> 启动
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
        if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.11 及以上版本' }

        & python -c "import fastapi, duckdb, pandas, pyarrow, langgraph" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host '缺少依赖，安装 requirements-dev.txt …'
            & python -m pip install -r requirements-dev.txt
            if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
        }

        & python scripts/lake_snapshot.py verify --lake data/lake 2>$null
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path 'artifacts/demo_lake.zip') {
                Write-Host '发现演示快照，恢复数据湖 …'
                & python scripts/lake_snapshot.py restore --lake data/lake --snapshot artifacts/demo_lake.zip
            } else {
                Write-Host '未找到演示快照，首次生成数据（需要几分钟）…'
                & python -m datagen.cli gen --days 30 --users 300000 --dramas 800 --lake data/lake
                if ($LASTEXITCODE -eq 0) { & python -m transform.cli run --lake data/lake }
                if ($LASTEXITCODE -eq 0) { & python -m transform.quality_cli gate --lake data/lake }
            }
            if ($LASTEXITCODE -ne 0) { throw '数据准备失败' }
        }

        & python -m api.server --lake data/lake --port 8000 --selfcheck
        if ($LASTEXITCODE -ne 0) { throw '启动自检失败' }
        Write-Host '自检通过，启动工作台 …'
        & python -m api.server --lake data/lake --port 8000
    }
    'validate'  { & python scripts/validate_metrics.py --summary }
    'ingest-templates' { & python -m ingest.cli template --out ingest/templates }
    'collect'          { & python -m collect.cli --out data/inbox --pages 3 --max-episodes 100 --load --lake data/lake }
    'ingest-sample'    { & python scripts/export_ingest_sample.py --lake data/lake --out data/inbox/sample --days 3 --force }
    'ingest-rehearsal' { & python -m scripts.ingest_rehearsal --fresh }
    'agent'     {
        if (-not $Question) { throw '用法：pwsh scripts/dev.ps1 agent -Question "最近7天各渠道的完播率"' }
        & python -m agent.cli --lake data/lake $Question
    }
    'eval'      { & python -m eval.run_eval --lake data/lake }
    'predict'   { & python -m predict.cli --lake data/lake --out artifacts/hit_report.json }
    'anomaly'   { & python -m anomaly.cli --lake data/lake }
    'web'       { & python -m api.server --lake data/lake --port 8000 }
    'demo'      { & python -m api.server --lake data/lake --port 8000 }
    'report'    { & python -m report.cli --lake data/lake --days 30 --out reports/latest.html }
    'coverage'  {
        & python -m pytest tests -q --cov=agent --cov=anomaly --cov=api --cov=dashboards --cov=forecast --cov=report --cov=semantic --cov=eval --cov=transform --cov-report=term --cov-fail-under=70
    }
    'test'      { & python -m pytest tests -q }
    'lint'      { & python -m ruff check .; & python -m ruff format --check . }
    'ci' {
        & python scripts/validate_metrics.py --summary
        if ($LASTEXITCODE -ne 0) { throw '指标字典校验失败' }
        & python -m ruff check .
        if ($LASTEXITCODE -ne 0) { throw 'lint 失败' }
        & python -m ruff format --check .
        if ($LASTEXITCODE -ne 0) { throw '格式检查失败' }
        & python -m pytest tests -q --cov=agent --cov=anomaly --cov=api --cov=dashboards --cov=forecast --cov=report --cov=semantic --cov=eval --cov=transform --cov-report=term --cov-fail-under=70
        if ($LASTEXITCODE -ne 0) { throw '测试或覆盖率未达标' }
    }
}
