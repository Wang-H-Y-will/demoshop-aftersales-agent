[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('CopySource', 'Prepare', 'StartDatabase', 'StartPolicy', 'StartBusiness', 'Verify', 'PublishIndex', 'StopDatabase', 'RepairMessageQueries')]
    [string]$Action,
    [string]$Target
)

$ErrorActionPreference = 'Stop'
if (!$Target) {
    $Target = if ($Action -in @('CopySource', 'PublishIndex') -and !(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'backend'))) {
        'D:\MyPython_code\DemoShop_Project1'
    } else { $PSScriptRoot }
}
$Target = (Resolve-Path -LiteralPath $Target).ProviderPath
$businessSource = 'D:\MyPython_code\dbos-demo-apps-main\python\reliable-refunds-langchain'
$policySource = 'D:\MyPython_code\policy-refund-agent-main'
$postgresSource = 'D:\MyPython_code\cs-agent\.runtime\postgres'
$business = Join-Path $Target 'backend\business'
$policy = Join-Path $Target 'backend\policy'
$frontend = Join-Path $Target 'frontend'
$runtime = Join-Path $Target '.runtime'
$pgBin = Join-Path $runtime 'postgres-bin\bin'
$pgData = Join-Path $runtime 'postgres-data'
$pgPort = 55432
$pgConfig = Join-Path $runtime 'database-local.json'
$marker = Join-Path $Target 'project1-local.ps1'
$verified = Join-Path $runtime 'http-verified.txt'
$guide = Join-Path $PSScriptRoot 'DemoShop_Project1_guide'

function Copy-Tree($from, $to) {
    if (!(Test-Path -LiteralPath $from -PathType Container)) { throw "Directory is missing: $from" }
    & robocopy.exe $from $to /E /XJ /XD __pycache__ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw "Copy failed: $from (robocopy $LASTEXITCODE)" }
}

function Copy-ListedFiles($from, $to, $names) {
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    foreach ($name in $names) { Copy-Item -LiteralPath (Join-Path $from $name) -Destination $to }
}

function Write-LocalJson($path, $value) {
    [IO.File]::WriteAllText($path, ($value | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
}

function Replace-SourceText($path, $replacements, [switch]$AllowApplied) {
    $content = [IO.File]::ReadAllText($path)
    foreach ($from in $replacements.Keys) {
        if (!$content.Contains($from)) {
            if ($AllowApplied -and $content.Contains($replacements[$from])) { continue }
            throw "Source layout has changed in $path. Expected: $from"
        }
        $content = $content.Replace($from, $replacements[$from])
    }
    [IO.File]::WriteAllText($path, $content, [Text.UTF8Encoding]::new($false))
}

function Repair-MessageQueries {
    # SQLite rowid preserves insertion order. PostgreSQL uses actual table columns.
    $newline = [Environment]::NewLine
    $ascending = 'order = "created_at, message_id" if self.store.is_postgres else "rowid"'
    $queries = @{
        '    def _detail(self,c,row):' = ('    def _detail(self,c,row):' + $newline + '        ' + $ascending)
        'c.execute("SELECT message_id,author_role,author_id,body,created_at FROM support_messages WHERE ticket_id=? ORDER BY rowid",' = 'c.execute(f"SELECT message_id,author_role,author_id,body,created_at FROM support_messages WHERE ticket_id=? ORDER BY {order}",'
        '            for m in c.execute("SELECT m.*,t.subject FROM support_messages m JOIN support_tickets t ON m.ticket_id=t.ticket_id WHERE t.owner_user_id=? AND m.author_role=''staff'' ORDER BY m.rowid DESC LIMIT 100",(owner,)):' = (
            '            order = "m.created_at DESC, m.message_id DESC" if self.store.is_postgres else "m.rowid DESC"' + $newline +
            '            for m in c.execute(f"SELECT m.*,t.subject FROM support_messages m JOIN support_tickets t ON m.ticket_id=t.ticket_id WHERE t.owner_user_id=? AND m.author_role=''staff'' ORDER BY {order} LIMIT 100",(owner,)):'
        )
    }
    $support = Join-Path $business 'reliable_refunds\support.py'
    if ([IO.File]::ReadAllText($support).Contains($ascending)) { $queries.Remove('    def _detail(self,c,row):') }
    Replace-SourceText $support $queries -AllowApplied
    Replace-SourceText (Join-Path $business 'reliable_refunds\service_chat.py') @{
        '            for m in c.execute("SELECT * FROM support_messages WHERE ticket_id=? ORDER BY rowid",(tid,)).fetchall():' = (
            '            ' + $ascending + $newline +
            '            for m in c.execute(f"SELECT * FROM support_messages WHERE ticket_id=? ORDER BY {order}",(tid,)).fetchall():'
        )
    } -AllowApplied
}

function Copy-Frontend {
    $html = Join-Path $businessSource 'html'
    $assets = Join-Path $html 'assets'
    $customer = Join-Path $frontend 'customer'
    $staff = Join-Path $frontend 'staff'
    $shared = Join-Path $frontend 'shared'
    Copy-ListedFiles $html $customer @('customer.html')
    Copy-ListedFiles $html $staff @('staff.html', 'staff_tasks.html')
    Copy-ListedFiles $assets (Join-Path $customer 'assets') @('customer.js', 'customer.css')
    Copy-ListedFiles $assets (Join-Path $staff 'assets') @('staff.js', 'staff-shell.js', 'task-monitor.js', 'service-chat.css')
    Copy-ListedFiles $assets $shared @('system.js', 'system.css', 'attachments.js', 'brand.svg')
    Copy-Tree (Join-Path $policySource 'product') (Join-Path $frontend 'policy')

    foreach ($page in @('customer\customer.html', 'staff\staff.html', 'staff\staff_tasks.html')) {
        $links = @{
            '/assets/system.js' = '/shared/system.js'
            '/assets/system.css' = '/shared/system.css'
            '/assets/brand.svg' = '/shared/brand.svg'
        }
        if ($page -ne 'staff\staff_tasks.html') { $links['/assets/attachments.js'] = '/shared/attachments.js' }
        Replace-SourceText (Join-Path $frontend $page) $links
    }
}

function Connect-FrontendPaths {
    foreach ($surface in @('customer', 'staff')) {
        $module = if ($surface -eq 'customer') { 'main.py' } else { 'staff_main.py' }
        $existingMount = if ($surface -eq 'customer') {
            'app.mount("/assets",StaticFiles(directory=str(ROOT/"html/assets"),check_dir=False),name="assets")'
        } else {
            'app.mount("/assets",StaticFiles(directory=str(ROOT/"html/assets")),name="assets")'
        }
        $mounts = @(
            'FRONTEND_DIR = ROOT.parents[1] / "frontend"'
            ('PAGE_DIR = FRONTEND_DIR / "{0}"' -f $surface)
            'app.mount("/assets", StaticFiles(directory=PAGE_DIR / "assets"), name="assets")'
            'app.mount("/shared", StaticFiles(directory=FRONTEND_DIR / "shared"), name="shared")'
        ) -join [Environment]::NewLine
        $paths = @{ $existingMount = $mounts }
        $paths[('ROOT/"html/{0}.html"' -f $surface)] = 'PAGE_DIR/"' + $surface + '.html"'
        if ($surface -eq 'staff') { $paths['ROOT/"html/staff_tasks.html"'] = 'PAGE_DIR/"staff_tasks.html"' }
        Replace-SourceText (Join-Path $business ('reliable_refunds\' + $module)) $paths
    }
    Replace-SourceText (Join-Path $policy 'app\api.py') @{
        'PRODUCT_DIR = ROOT / "product"' = 'PRODUCT_DIR = ROOT.parents[1] / "frontend" / "policy"'
        "ROOT/'product/field-evaluation.html'" = "PRODUCT_DIR/'field-evaluation.html'"
    }
}

function Add-RefundDemoOrder {
    $seedPath = Join-Path $business 'data\demo_orders_v1.json'
    $seed = Get-Content -LiteralPath $seedPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($seed.orders | Where-Object { $_.order_id -eq 201 }) { return }
    $sample = $seed.orders | Where-Object { $_.order_id -eq 101 } | Select-Object -First 1
    if (!$sample) { throw 'Demo order 101 is missing.' }
    $order = $sample | ConvertTo-Json | ConvertFrom-Json
    $today = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(8))
    $order.order_id = 201
    $order.order_date = $today.AddDays(-1).ToString('yyyy-MM-dd')
    $order.receipt_date = $today.ToString('yyyy-MM-dd')
    $seed.orders = @($seed.orders) + @($order)
    Write-LocalJson $seedPath $seed
}

function Test-ProjectHttp {
    $pages = @(
        'http://127.0.0.1:18000/'
        'http://127.0.0.1:18002/'
        'http://127.0.0.1:18002/staff/tasks-ui'
        'http://127.0.0.1:18001/'
        'http://127.0.0.1:18001/rag/field-evaluation'
    )
    foreach ($page in $pages) {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $page -TimeoutSec 10
        Write-Host "OK $page"
        $assets = [regex]::Matches($response.Content, '(?:src|href)=["''](/(?:assets|shared|static)/[^"''\s>]+)')
        foreach ($asset in $assets) {
            $url = [Uri]::new([Uri]$page, $asset.Groups[1].Value)
            Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 10 | Out-Null
        }
    }
    foreach ($port in @(18000, 18001, 18002)) {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 10
        if ($health.status -ne 'ok') { throw "Service on port $port is not healthy." }
        if ($port -eq 18001 -and ($health.embedding_ready -ne 'yes' -or $health.hybrid_ready -ne 'yes')) {
            throw 'The policy service has not loaded both retrieval lanes.'
        }
    }
    foreach ($api in @('http://127.0.0.1:18000/orders/201', 'http://127.0.0.1:18000/policy/library',
                      'http://127.0.0.1:18000/notifications',
                      'http://127.0.0.1:18002/staff/session',
                      'http://127.0.0.1:18001/evaluation/rag-v2/latest')) {
        Invoke-RestMethod -Uri $api -TimeoutSec 10 | Out-Null
        Write-Host "OK $api"
    }
    $question = '{"query":"\u7535\u5b50\u4ea7\u54c1\u5df2\u7ecf\u901a\u7535\u4e14\u786e\u8ba4\u6709\u7f3a\u9677\uff0c\u8fd8\u80fd\u9000\u6b3e\u5417\uff1f","policy_id":"demo-shop-refund","category":"electronics"}'
    $evidence = Invoke-RestMethod -Uri 'http://127.0.0.1:18001/search' -Method Post -ContentType 'application/json; charset=utf-8' -Body $question -TimeoutSec 60
    if ($evidence.retrieval -ne 'bm25_semantic' -or $evidence.retrieval_status.degraded -ne $false -or
        !($evidence.retrieval_trace | Where-Object { $_.rerank_mode -eq 'cross_encoder' -and $_.clause_id -eq 'POL-004' })) {
        throw 'Policy smoke check did not return POL-004 through BM25 + E5 and BGE reranking.'
    }
    (Get-Date -Format o) | Set-Content -LiteralPath $verified -Encoding ASCII
    Write-Host 'HTTP and retrieval checks passed. Now complete the manual checks in README.md.'
}

function New-LocalPassword {
    return [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
}

function Start-ProjectDatabase {
    $pgCtl = Join-Path $pgBin 'pg_ctl.exe'
    if (!(Test-Path -LiteralPath (Join-Path $pgData 'PG_VERSION'))) {
        throw 'Run Prepare before starting the database.'
    }
    & $pgCtl -D $pgData status | Out-Null
    if ($LASTEXITCODE -eq 0) { return }
    $options = "-h 127.0.0.1 -p $pgPort"
    $serverLog = Join-Path $runtime 'postgres.log'
    $arguments = @('-D', ('"' + $pgData + '"'), '-l', ('"' + $serverLog + '"'), '-o', ('"' + $options + '"'), '-w', 'start')
    $process = Start-Process -FilePath $pgCtl -ArgumentList $arguments -WindowStyle Hidden -PassThru
    if (!$process.WaitForExit(60000) -or $process.ExitCode -ne 0) {
        throw "Database startup failed. Open $serverLog for details."
    }
}

function Install-ProjectPython($sourceDirectory, $directory) {
    $environment = Join-Path $directory '.venv'
    & py -3.12 -m venv --without-pip $environment
    if ($LASTEXITCODE -ne 0) { throw "Creating the Python environment failed in $directory." }
    $from = Join-Path $sourceDirectory '.venv\Lib\site-packages'
    $to = Join-Path $environment 'Lib\site-packages'
    & robocopy.exe $from $to /E /XJ /XD __pycache__ policy_refund_agent-0.1.0.dist-info /XF _editable_impl_policy_refund_agent.pth /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw "Copying Python dependency files failed in $directory." }
}

function Copy-E5Model {
    @'
import json
from pathlib import Path
import shutil
import sys

source, target = (Path(arg) for arg in sys.argv[1:])
revision = json.loads((target / 'data/embedding_model.json').read_text(encoding='utf-8'))['revision']
snapshot = Path('.cache/huggingface/hub/models--intfloat--multilingual-e5-small/snapshots') / revision
shutil.copytree(source / snapshot, target / snapshot, dirs_exist_ok=True, symlinks=False)
'@ | & py -3.12 - $policySource $policy
    if ($LASTEXITCODE -ne 0) { throw 'Copying the pinned E5 model failed.' }
}

if ($Action -eq 'CopySource') {
    if (Get-ChildItem -LiteralPath $Target -Force | Select-Object -First 1) {
        throw "CopySource requires an empty destination: $Target"
    }
    $guideFiles = @('README.md', 'SOURCE_INDEX.md')
    foreach ($name in $guideFiles) {
        if (!(Test-Path -LiteralPath (Join-Path $guide $name) -PathType Leaf)) {
            throw "The migration guide file is missing: $guide\$name"
        }
    }
    foreach ($name in @('reliable_refunds', 'config', 'migrations')) {
        Copy-Tree (Join-Path $businessSource $name) (Join-Path $business $name)
    }
    foreach ($name in @('app', 'config')) {
        Copy-Tree (Join-Path $policySource $name) (Join-Path $policy $name)
    }
    $packageFiles = @('pyproject.toml', 'uv.lock', 'requirements.txt', 'README.md')
    Copy-ListedFiles $businessSource $business ($packageFiles + @('alembic.ini', 'dbos-config.yaml'))
    Copy-ListedFiles $policySource $policy $packageFiles
    foreach ($pair in @(@($businessSource, $business), @($policySource, $policy))) {
        Copy-ListedFiles (Join-Path $pair[0] 'docs') (Join-Path $pair[1] 'docs') @('UPSTREAM_README.md')
        Get-ChildItem -LiteralPath $pair[0] -File -Filter 'LICENSE*' | Copy-Item -Destination $pair[1]
    }
    Copy-ListedFiles (Join-Path $businessSource 'scripts') (Join-Path $business 'scripts') @('serve_local.py')
    Copy-ListedFiles (Join-Path $businessSource 'data') (Join-Path $business 'data') @(
        'demo_orders_v1.json', 'local_runtime.json', 'model_pricing.json', 'retrieval_model_manifest.json',
        'rule_manifest.json', 'service_knowledge_manifest.json'
    )
    Copy-ListedFiles (Join-Path $policySource 'data') (Join-Path $policy 'data') @(
        'refund_policy.md', 'demoshop_catalog.md', 'demoshop_service_standard.md',
        'policy_manifest.json', 'knowledge_manifest.json', 'synonyms.json', 'section_aliases.json',
        'model_pricing.json', 'embedding_model.json', 'rerank_model.json', 'semantic_index.json',
        'knowledge_index.json', 'index_manifest.json', 'chunk_manifest.json', 'knowledge_chunk_manifest.json'
    )
    Copy-Frontend
    Connect-FrontendPaths
    Repair-MessageQueries
    $businessSettingsPath = Join-Path $business 'config\runtime.json'
    $businessSettings = Get-Content -LiteralPath $businessSettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $businessSettings.port = 18000
    $businessSettings.staff_port = 18002
    $businessSettings.policy_url = 'http://127.0.0.1:18001'
    Write-LocalJson $businessSettingsPath $businessSettings
    $localSettingsPath = Join-Path $business 'data\local_runtime.json'
    $localSettings = Get-Content -LiteralPath $localSettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $localSettings.database_path = 'artifacts/local-demo.sqlite'
    Write-LocalJson $localSettingsPath $localSettings
    $policySettingsPath = Join-Path $policy 'config\runtime.json'
    $policySettings = Get-Content -LiteralPath $policySettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $policySettings.port = 18001
    $policySettings.business_url = 'http://127.0.0.1:18000'
    $policySettings.cors_origins = @('http://127.0.0.1:18000', 'http://127.0.0.1:18001', 'http://127.0.0.1:18002')
    $policySettings.rerank_model_dir = '.cache/models/bge-reranker-v2-m3'
    Write-LocalJson $policySettingsPath $policySettings
    @'
.venv/
.cache/
.runtime/
__pycache__/
*.pyc
.env
*.local.json
backend/business/artifacts/
backend/policy/data/chroma/
backend/policy/artifacts/agent_usage/
'@ | Set-Content -LiteralPath (Join-Path $Target '.gitignore') -Encoding ASCII
    New-Item -ItemType Directory -Path (Join-Path $Target '.vscode') | Out-Null
    @'
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "DemoShop: customer service",
      "type": "debugpy",
      "request": "launch",
      "module": "reliable_refunds.main",
      "python": "${workspaceFolder}/backend/business/.venv/Scripts/python.exe",
      "cwd": "${workspaceFolder}/backend/business",
      "console": "integratedTerminal",
      "justMyCode": true,
      "env": {
        "DBOS_DATABASE_URL": "",
        "PORT": "18000",
        "POLICY_SERVICE_URL": "http://127.0.0.1:18001",
        "DEMO_USER_ID": "U001",
        "ENABLE_REFUND_TOOLS": "false"
      }
    }
  ]
}
'@ | Set-Content -LiteralPath (Join-Path $Target '.vscode\launch.json') -Encoding ASCII
    Copy-Item -LiteralPath $PSCommandPath -Destination $marker
    Copy-ListedFiles $guide $Target @('README.md')
    Write-Host "Source copied to $Target. Next: run project1-local.ps1 -Action Prepare -Target `"$Target`"."
    Write-Host 'Open README.md for setup and verification instructions.'
    return
}

if (!(Test-Path -LiteralPath $marker)) { throw "Run CopySource first for $Target." }
if (!(Test-Path -LiteralPath $frontend -PathType Container) -or !(Test-Path -LiteralPath $business -PathType Container)) {
    throw "This folder does not have the split frontend/backend layout: $Target"
}

if ($Action -eq 'Verify') {
    Test-ProjectHttp
    return
}

if ($Action -eq 'RepairMessageQueries') {
    Repair-MessageQueries
    Write-Host 'PostgreSQL message queries repaired. Restart the customer and staff services to load the changes.'
    return
}

if ($Action -eq 'PublishIndex') {
    if (!(Test-Path -LiteralPath $verified -PathType Leaf)) { throw 'Run Verify before publishing the index.' }
    $sourceIndex = Join-Path $guide 'SOURCE_INDEX.md'
    if (!(Test-Path -LiteralPath $sourceIndex -PathType Leaf)) {
        throw 'Run PublishIndex using the original Copy-DemoShopProject1.ps1 in the outputs directory.'
    }
    $links = [regex]::Matches([IO.File]::ReadAllText($sourceIndex), '\]\(([^)]+)\)')
    foreach ($link in $links) {
        $relative = $link.Groups[1].Value
        if (!(Test-Path -LiteralPath (Join-Path $Target $relative))) { throw "The index link is missing: $relative" }
    }
    Copy-Item -LiteralPath $sourceIndex -Destination (Join-Path $Target 'SOURCE_INDEX.md')
    Write-Host "Source index published: $Target\SOURCE_INDEX.md"
    return
}

if ($Action -eq 'Prepare') {
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    $assetsReady = Join-Path $runtime 'assets-ready.txt'
    if (!(Test-Path -LiteralPath $assetsReady)) {
        Copy-Tree $postgresSource (Join-Path $runtime 'postgres-bin')
        Copy-Tree (Join-Path $policySource 'data\chroma') (Join-Path $policy 'data\chroma')
        $bge = '.cache\models\bge-reranker-v2-m3'
        Copy-E5Model
        Copy-Tree (Join-Path $policySource $bge) (Join-Path $policy $bge)
        foreach ($kind in @('evaluation', 'rag_validation', 'rag_v2', 'rag_field')) {
            $reports = Join-Path $policySource ('artifacts\' + $kind)
            foreach ($report in Get-ChildItem -LiteralPath $reports -Recurse -Filter 'summary.json' -File) {
                $relative = $report.DirectoryName.Substring($reports.Length).TrimStart('\')
                $destination = Join-Path (Join-Path $policy ('artifacts\' + $kind)) $relative
                Copy-ListedFiles $report.DirectoryName $destination @('summary.json')
            }
        }
        'ready' | Set-Content -LiteralPath $assetsReady -Encoding ASCII
    }
    Install-ProjectPython $businessSource $business
    Install-ProjectPython $policySource $policy

    if (!(Test-Path -LiteralPath $pgConfig)) {
        Write-LocalJson $pgConfig @{
            admin = New-LocalPassword
            business = New-LocalPassword
            policy = New-LocalPassword
        }
    }
    $secrets = Get-Content -LiteralPath $pgConfig -Raw -Encoding UTF8 | ConvertFrom-Json
    if (!(Test-Path -LiteralPath (Join-Path $pgData 'PG_VERSION'))) {
        $passwordFile = Join-Path $runtime 'initdb-password.txt'
        try {
            $secrets.admin | Set-Content -LiteralPath $passwordFile -Encoding ASCII
            & (Join-Path $pgBin 'initdb.exe') -D $pgData -U demoshop_admin --encoding=UTF8 --locale=C --auth=scram-sha-256 "--pwfile=$passwordFile"
            if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL initialization failed.' }
        } finally { Remove-Item -LiteralPath $passwordFile -ErrorAction SilentlyContinue }
    }
    Start-ProjectDatabase
    $oldPassword = $env:PGPASSWORD
    try {
        $env:PGPASSWORD = $secrets.admin
        @"
SELECT 'CREATE ROLE demoshop_business LOGIN PASSWORD ''$($secrets.business)''' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='demoshop_business') \gexec
SELECT 'CREATE ROLE demoshop_policy LOGIN PASSWORD ''$($secrets.policy)''' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='demoshop_policy') \gexec
SELECT 'CREATE DATABASE demoshop_p1_business OWNER demoshop_business' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='demoshop_p1_business') \gexec
SELECT 'CREATE DATABASE demoshop_p1_policy OWNER demoshop_policy' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='demoshop_p1_policy') \gexec
REVOKE CONNECT ON DATABASE demoshop_p1_business FROM PUBLIC;
REVOKE CONNECT ON DATABASE demoshop_p1_policy FROM PUBLIC;
"@ | & (Join-Path $pgBin 'psql.exe') -X -w -h 127.0.0.1 -p $pgPort -U demoshop_admin -d postgres -v ON_ERROR_STOP=1 -q
        if ($LASTEXITCODE -ne 0) { throw 'Creating project databases failed.' }
    } finally { $env:PGPASSWORD = $oldPassword }
    Write-LocalJson (Join-Path $business 'data\.postgres.local.json') @{
        business_url = "postgresql+psycopg://demoshop_business:$($secrets.business)@127.0.0.1:$pgPort/demoshop_p1_business"
    }
    Write-LocalJson (Join-Path $policy 'data\.postgres.local.json') @{
        usage_url = "postgresql+psycopg://demoshop_policy:$($secrets.policy)@127.0.0.1:$pgPort/demoshop_p1_policy"
    }
    Push-Location -LiteralPath $business
    $oldDatabase = $env:DBOS_DATABASE_URL
    try {
        $env:DBOS_DATABASE_URL = $null
        Add-RefundDemoOrder
        & '.\.venv\Scripts\python.exe' -m reliable_refunds.business --import-demo
        if ($LASTEXITCODE -ne 0) { throw 'Could not initialize the demo business data.' }
    } finally {
        $env:DBOS_DATABASE_URL = $oldDatabase
        Pop-Location
    }
    Write-Host 'Prepared. Run StartPolicy and StartBusiness in separate PowerShell windows.'
    return
}

if ($Action -eq 'StopDatabase') {
    & (Join-Path $pgBin 'pg_ctl.exe') -D $pgData -m fast -w stop
    if ($LASTEXITCODE -ne 0) { throw 'Database stop failed.' }
    return
}

if (!(Test-Path -LiteralPath (Join-Path $business 'data\.postgres.local.json'))) {
    throw 'Run Prepare before starting the project.'
}
Start-ProjectDatabase
if ($Action -eq 'StartDatabase') { return }

if (!$env:DEEPSEEK_API_KEY) {
    $env:DEEPSEEK_API_KEY = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY', 'User')
}
if (!$env:DEEPSEEK_API_KEY) {
    $env:DEEPSEEK_API_KEY = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY', 'Machine')
}
if (!$env:DEEPSEEK_API_KEY) { throw 'The local DEEPSEEK_API_KEY environment variable is missing.' }
$env:PYTHONIOENCODING = 'utf-8'
if ($Action -eq 'StartPolicy') {
    Set-Location -LiteralPath $policy
    $env:PORT = '18001'
    $env:BUSINESS_SERVICE_URL = 'http://127.0.0.1:18000'
    $env:PRA_RETRIEVAL_METHOD = 'bm25_semantic'
    & '.\.venv\Scripts\python.exe' -m uvicorn app.api:app --host 127.0.0.1 --port 18001
} else {
    Set-Location -LiteralPath $business
    $env:DBOS_DATABASE_URL = $null
    $env:PORT = '18000'
    $env:STAFF_PORT = '18002'
    $env:POLICY_SERVICE_URL = 'http://127.0.0.1:18001'
    $env:DEMO_USER_ID = 'U001'
    $env:DEMO_ALLOW_IDENTITY_HEADER = 'false'
    $env:ENABLE_REFUND_TOOLS = 'true'
    $env:REFUND_EMAIL_MODE = 'console'
    & '.\.venv\Scripts\python.exe' -m scripts.serve_local
}
exit $LASTEXITCODE
