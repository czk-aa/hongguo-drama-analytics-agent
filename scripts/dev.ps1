# Windows 下的 Makefile 替代：pwsh scripts/dev.ps1 <command>
# 用法示例：pwsh scripts/dev.ps1 up-core
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('up', 'up-core', 'down', 'clean', 'ps', 'health', 'topics', 'gen', 'rules', 'transform', 'gate', 'lineage', 'metrics', 'snapshot', 'validate', 'ingest-templates', 'agent', 'web', 'eval', 'predict', 'anomaly', 'test', 'lint', 'ci')]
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
    'ps'      { Invoke-Compose @('ps') }
    'health'  { Invoke-Compose @('ps', '--format', 'table {{.Name}}\t{{.Status}}') }
    'topics'  {
        & docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list
    }
    'gen'       { & python -m datagen.cli gen --days 30 --users 300000 --dramas 800 --lake data/lake }
    'rules'     { & python -m datagen.cli rules --lake data/lake }
    'transform' { & python -m transform.cli run --lake data/lake }
    'gate'      { & python -m transform.quality_cli gate --lake data/lake }
    'lineage'   { & python -m transform.quality_cli lineage --lake data/lake }
    'metrics'   { & python -m semantic.cli --lake data/lake --date 2026-01-30 --start 2026-01-24 }
    'snapshot'  { & python scripts/metric_snapshot.py --lake data/lake }
    'validate'  { & python scripts/validate_metrics.py --summary }
    'ingest-templates' { & python -m ingest.cli template --out ingest/templates }
    'agent'     {
        if (-not $Question) { throw '用法：pwsh scripts/dev.ps1 agent -Question "最近7天各渠道的完播率"' }
        & python -m agent.cli --lake data/lake $Question
    }
    'eval'      { & python -m eval.run_eval --lake data/lake }
    'predict'   { & python -m predict.cli --lake data/lake --out artifacts/hit_report.json }
    'anomaly'   { & python -m anomaly.cli --lake data/lake }
    'web'       { & python -m api.server --lake data/lake --port 8000 }
    'test'      { & python -m pytest tests -q }
    'lint'      { & python -m ruff check agent anomaly api dashboards datagen eval ingest predict semantic scripts tests transform; & python -m ruff format --check agent anomaly api dashboards datagen eval ingest predict semantic scripts tests transform }
    'ci' {
        & python scripts/validate_metrics.py --summary
        if ($LASTEXITCODE -ne 0) { throw '指标字典校验失败' }
        & python -m pytest tests -q
        if ($LASTEXITCODE -ne 0) { throw '测试失败' }
    }
}
