[CmdletBinding()]
param([string]$BackendEnv, [switch]$CheckOnly, [switch]$UseLocalImages)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
function Invoke-WorkspaceCompose {
    & docker compose --project-name gronotix-app -f compose.yaml @args
    if ($LASTEXITCODE -ne 0) { throw 'Compose failed. No database reset or migration was requested.' }
}
$shared = @()
foreach ($name in 'postgres','redis','objectstore') {
    $info = docker inspect "gronotix-local-v1-$name-1" --format '{{json .NetworkSettings.Networks}}'
    if ($LASTEXITCODE -ne 0) { throw "Existing Gronotix $name container missing." }
    $net = $info | ConvertFrom-Json
    $names = @($net.PSObject.Properties | Where-Object { $_.Value.Aliases -contains $name -and $_.Value.IPAddress } | Select-Object -ExpandProperty Name)
    if ($name -eq 'postgres') { $shared = $names }
    else { $shared = @($shared | Where-Object { $names -contains $_ }) }
}
if ($shared.Count -ne 1) { throw 'Expected one shared network with postgres, redis and objectstore DNS aliases.' }
$env:WF_DATA_NETWORK = $shared[0]
Write-Host "Existing data network: $env:WF_DATA_NETWORK"
if (!$BackendEnv) {
    $BackendEnv = 'C:\gronotix-local\workspace.backend.env'
}
if (!(Test-Path -LiteralPath $BackendEnv -PathType Leaf)) {
    Write-Host 'Candidate file paths only. Verify which file holds your backend credentials locally.'
    Get-ChildItem -Path 'C:\gronotix-local','C:\Gronotix-Backend-Setup','C:\Gronotix-Hosted-Auth-Recovery' -File -Force -Recurse -Filter '*env*' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '(^\.env$|\.env$|^\.env\.(production|local)$)' -and $_.FullName -notmatch 'node_modules|\.venv|backups' } |
        Select-Object -ExpandProperty FullName
    throw 'Supply -BackendEnv with your existing absolute backend env file path. See README.md.'
}
$env:WF_BACKEND_ENV = (Resolve-Path -LiteralPath $BackendEnv).Path.Replace('\','/')
Invoke-WorkspaceCompose config --quiet
if (!$UseLocalImages) { Invoke-WorkspaceCompose build }
Invoke-WorkspaceCompose run --rm --no-deps backend python start_api.py --check
if ($CheckOnly) { return }
Invoke-WorkspaceCompose up -d --no-build --pull never --wait --wait-timeout 180
foreach ($path in '/login','/backend/health/ready','/api/v1/health/live') {
    $status = curl.exe -sS --max-time 15 -o NUL -w '%{http_code}' "http://127.0.0.1:3001$path"
    Write-Host "$path HTTP $status"
    if ($status -ne '200') { throw 'Local verification failed. Keep tunnel routing unchanged.' }
}
Write-Host 'Workspace HTTP checks passed.'
$probe = 'http://127.0.0.1:18001/api/v1/workspaces/00000000-0000-0000-0000-000000000001/api-key-auth/context'
foreach ($check in @(
    @{ Url = 'http://127.0.0.1:18001/'; Expected = '404' }
    @{ Url = $probe; Expected = '401' }
)) {
    $status = curl.exe -sS --max-time 15 -o NUL -H 'Host: api.gronotix.com' -w '%{http_code}' $check.Url
    Write-Host "API boundary HTTP $status (expected $($check.Expected))"
    if ($status -ne $check.Expected) { throw 'API boundary check failed. Do not publish the API route.' }
}
Write-Host 'API boundary checks passed.'
