# 本地演示启动脚本（项目二）
# 用法：在 PowerShell 里进入项目目录后运行
#   .\run_demo.ps1
# 保持这个窗口不关；打开 http://127.0.0.1:8000 。按 Ctrl+C 停止。
# 需要：Docker Desktop 已启动、系统 Python 已安装项目依赖（fastapi/uvicorn/sqlalchemy/psycopg/httpx）。
param([int]$AppPort = 8000)

$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Path 'logs' -Force | Out-Null


function Get-DotEnvValue([string]$name) {
    $f = Join-Path $root '.env'
    if (-not (Test-Path $f)) { return $null }
    $line = Select-String -Path $f -Pattern "^\s*$name\s*=" | Select-Object -First 1
    if (-not $line) { return $null }
    $v = $line.Line.Split('=', 2)[1].Trim()
    return $v.Trim('"').Trim("'")
}

# 真实 GitHub 模式：显式 USE_REAL_GITHUB=1，并需要 GITHUB_TOKEN + GITHUB_REPO；默认仍是 mock
$realGithub = ($env:USE_REAL_GITHUB -and (@('1','true','yes','on') -contains $env:USE_REAL_GITHUB.ToLower()))
if (-not $realGithub) {
    $v = Get-DotEnvValue 'USE_REAL_GITHUB'
    if ($v -and (@('1','true','yes','on') -contains $v.ToLower())) { $realGithub = $true }
}
foreach ($k in 'GITHUB_API_BASE','GITHUB_TOKEN','GITHUB_REPO') {
    if (-not [Environment]::GetEnvironmentVariable($k, 'Process')) {
        $v = Get-DotEnvValue $k
        if ($v) { [Environment]::SetEnvironmentVariable($k, $v, 'Process') }
    }
}
if ($realGithub) {
    if (-not $env:GITHUB_TOKEN) {
        Write-Host 'USE_REAL_GITHUB=1 但缺少 GITHUB_TOKEN（请在 .env 或环境变量中设置）。' -ForegroundColor Red
        exit 1
    }
    if (-not $env:GITHUB_REPO) {
        Write-Host 'USE_REAL_GITHUB=1 但缺少 GITHUB_REPO（owner/repo）。' -ForegroundColor Red
        exit 1
    }
    if (-not $env:GITHUB_API_BASE) { $env:GITHUB_API_BASE = 'https://api.github.com' }
    $env:USE_REAL_GITHUB = '1'
}

# 本地演示不需要走系统代理；去掉代理变量也避免 Start-Process 因大小写重复的环境变量报错
foreach ($n in 'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY') {
    [Environment]::SetEnvironmentVariable($n, $null, 'Process')
}

function Test-PortInUse([int]$port) {
    return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

$ports = @($AppPort, 9000)
if (-not $realGithub) { $ports += 9100 }
foreach ($p in $ports) {
    if (Test-PortInUse $p) {
        Write-Host "端口 $p 已被占用，请先停掉旧进程（可用 Get-NetTCPConnection -LocalPort $p）。" -ForegroundColor Red
        exit 1
    }
}

docker compose up -d db | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host '无法启动数据库：请确认 Docker Desktop 已启动（docker ps 可用）。' -ForegroundColor Red
    exit 1
}

$dbOk = $false
for ($i = 0; $i -lt 45; $i++) {
    python -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1',5434))==0 else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $dbOk = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $dbOk) {
    Write-Host '数据库 127.0.0.1:5434 未就绪。可运行 docker compose logs db 查看原因。' -ForegroundColor Red
    exit 1
}

$env:DATABASE_URL = 'postgresql+psycopg://postgres:postgres@127.0.0.1:5434/postgres'
$env:TARGET_BASE_URL = 'http://127.0.0.1:9000'
if ($realGithub) {
    Write-Host "真实 GitHub 模式：$($env:GITHUB_API_BASE) / $($env:GITHUB_REPO)（不会启动 mock GitHub）" -ForegroundColor Yellow
} else {
    $env:GITHUB_API_BASE = 'http://127.0.0.1:9100'
    $env:GITHUB_REPO = 'demo/demo-store'
    $env:GITHUB_TOKEN = ''
}

# Agent 模式需要模型 key：优先用环境变量；否则尝试读取兄弟项目（项目一）的 .env
if (-not $env:OPENAI_API_KEY) {
    $sib = Join-Path (Split-Path $root -Parent) 'gpt-researcher-hybrid-retrieval\.env'
    if (Test-Path $sib) {
        $line = Select-String -Path $sib -Pattern '^OPENAI_API_KEY=' | Select-Object -First 1
        if ($line) { $env:OPENAI_API_KEY = $line.Line.Split('=', 2)[1].Trim() }
        $b = Select-String -Path $sib -Pattern '^OPENAI_BASE_URL=' | Select-Object -First 1
        if ($b -and -not $env:OPENAI_BASE_URL) { $env:OPENAI_BASE_URL = $b.Line.Split('=', 2)[1].Trim() }
    }
}
$hasKey = [bool]$env:OPENAI_API_KEY

function Wait-Http([string]$url, [int]$seconds) {
    for ($i = 0; $i -lt $seconds; $i++) {
        python -c "import urllib.request; urllib.request.urlopen('$url', timeout=2)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Start-Svc([string]$name, [string[]]$argList) {
    $out = Join-Path $root "logs\$name.out.log"
    $err = Join-Path $root "logs\$name.err.log"
    return Start-Process python -ArgumentList $argList -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $out -RedirectStandardError $err
}

$procs = @()
try {
    # 先起 mock/（非真实模式才起 mock GitHub）并等就绪：应用启动时会从 mock 拉 OpenAPI 生成接口和基线用例。
    $procs += Start-Svc 'mock' @('-m', 'uvicorn', 'mock_server.main:app', '--host', '127.0.0.1', '--port', '9000')
    if (-not $realGithub) {
        $procs += Start-Svc 'mockgh' @('-m', 'uvicorn', 'mock_github.main:app', '--host', '127.0.0.1', '--port', '9100')
    }
    if (-not (Wait-Http 'http://127.0.0.1:9000/health' 30)) {
        Write-Host 'mock 被测服务未就绪，查看 logs\mock.err.log。' -ForegroundColor Red
        exit 1
    }
    if (-not $realGithub -and -not (Wait-Http 'http://127.0.0.1:9100/health' 30)) {
        Write-Host 'mock GitHub 未就绪，查看 logs\mockgh.err.log。' -ForegroundColor Red
        exit 1
    }

    $procs += Start-Svc 'app' @('-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', "$AppPort")
    if (-not (Wait-Http "http://127.0.0.1:$AppPort/health" 60)) {
        Write-Host '应用未能在 60 秒内就绪，查看 logs\app.err.log。' -ForegroundColor Red
        exit 1
    }

    Write-Host ''
    Write-Host '演示环境已启动：' -ForegroundColor Green
    Write-Host "  测试台        http://127.0.0.1:$AppPort"
    Write-Host "  变更工作台    http://127.0.0.1:$AppPort/changes"
    Write-Host '  账号          tester@demo.com / demo1234   （管理员 admin@demo.com / demo1234）'
    Write-Host "  Agent 模式    $(if ($hasKey) { '已配置模型 key' } else { '未配置 OPENAI_API_KEY，会自动降级为流水线' })"
    Write-Host "  GitHub        $(if ($realGithub) { '真实接口 ' + $env:GITHUB_API_BASE + ' / ' + $env:GITHUB_REPO } else { 'mock 127.0.0.1:9100 / demo/demo-store' })"
    Write-Host '  数据库        docker compose db（127.0.0.1:5434）'
    Write-Host ''
    Write-Host '按 Ctrl+C 停止全部服务。' -ForegroundColor Yellow
    while ($true) { Start-Sleep -Milliseconds 500 }
}
finally {
    foreach ($p in $procs) {
        if ($p -and -not $p.HasExited) {
            Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
