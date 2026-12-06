param(
    [Parameter(Mandatory = $true)] [string] $ZipPath,
    [Parameter(Mandatory = $true)] [string] $HashPath,
    [string] $BackendPath = 'E:\ETL\ETL_DIARCO\PDD\backend',
    [string] $PythonPath = 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$zip = (Resolve-Path -LiteralPath $ZipPath).Path
$hashFile = (Resolve-Path -LiteralPath $HashPath).Path
$backend = (Resolve-Path -LiteralPath $BackendPath).Path
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "No existe Python del worker: $PythonPath"
}
$expected = ((Get-Content -LiteralPath $hashFile -Raw).Trim() -split '\s+')[0]
if ($expected -notmatch '^[0-9a-fA-F]{64}$') {
    throw 'Archivo SHA256 invalido'
}
$actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
if ($actual -ne $expected.ToUpperInvariant()) {
    throw "SHA256 distinto: esperado=$expected actual=$actual"
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmssfff'
$release = [IO.Path]::GetFileNameWithoutExtension($zip)
if ($release -notmatch '^pdd-sgm-bridge-hotfix-r[0-9]+$') {
    throw "Nombre de ZIP inesperado: $release"
}
$stage = Join-Path ([IO.Path]::GetTempPath()) "$release-$stamp"
$backup = Join-Path (Split-Path -Parent $backend) "$release-backup-$stamp"
Expand-Archive -LiteralPath $zip -DestinationPath $stage

$files = @(
    'pdd_backend/jobs/sgm_bridge.py',
    'pdd_backend/flows/sgm_bridge.py',
    'tools/sgm_bridge_preflight_runtime.py',
    'tools/sgm_bridge_rpc_runtime_probe.py',
    'prefect.dmz-bridge.yaml',
    'prefect.prod.yaml',
    '.env.sgm-bridge-prod.example'
)
foreach ($relative in $files) {
    $source = Join-Path $stage $relative
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Falta archivo en ZIP: $relative"
    }
}

foreach ($relative in $files) {
    $current = Join-Path $backend $relative
    if (Test-Path -LiteralPath $current -PathType Leaf) {
        $saved = Join-Path $backup $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $saved) -Force | Out-Null
        Copy-Item -LiteralPath $current -Destination $saved
    }
}
foreach ($relative in $files) {
    $source = Join-Path $stage $relative
    $target = Join-Path $backend $relative
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination $target -Force
}

$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = $backend
    & $PythonPath -c 'from pdd_backend.jobs.sgm_bridge import BRIDGE_ROUTE_VERSION; print(BRIDGE_ROUTE_VERSION)'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo importar el puente instalado' }
} finally {
    $env:PYTHONPATH = $previousPythonPath
}

Write-Output "ARCHIVOS_INSTALADOS backup=$backup stage=$stage"
Write-Output 'No se modificaron .env reales, deployments Prefect ni gates de escritura.'
