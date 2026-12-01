<#
.SYNOPSIS
  Docker smoke test for the DocuMind AI Compose stack (task 56.4; Req 15.2, 15.8, 15.12, 15.13).

.DESCRIPTION
  Run from the deployment directory (quote the path if it contains spaces):
    cd "<workspace>\deployment"
    powershell -File scripts\smoke.ps1 [-OllamaProfile]

  Steps:
    1 docker version              (exit code 2 when Docker is missing)
    2 docker compose config       (exit 0, ports loopback-only)
    3 docker compose up -d        (every service running within 120 s)
    4 GET /api/health             (poll every 2 s, at most 120 s)
    5 loopback-only binding       (non-loopback address refused or times out, 3 s)
    6 docker compose down         (in a finally block)

  Migrations: the app never migrates silently and /api/health reports the database as available
  even on an empty SQLite file, so step 3 runs "docker compose run --rm backend alembic upgrade head"
  before "up -d". Exit codes: 0 all steps passed or not testable, 1 a step failed, 2 Docker missing.
  A dated section is appended to docs\spikes\docker-smoke.md. Earlier sections are never overwritten.
#>
param(
    [switch]$OllamaProfile
)

$ErrorActionPreference = 'Continue'
$StartupLimitSeconds = 120
$HealthLimitSeconds = 120
$HealthIntervalSeconds = 2
$ConnectTimeoutSeconds = 3
$QdrantPort = 6333
if ($env:DOCUMIND_QDRANT_PORT) {
    $parsedPort = 0
    if ([int]::TryParse($env:DOCUMIND_QDRANT_PORT, [ref]$parsedPort) -and $parsedPort -ge 1 -and $parsedPort -le 65535) {
        $QdrantPort = $parsedPort
    } else {
        Write-Host ('Ignoring invalid DOCUMIND_QDRANT_PORT "' + $env:DOCUMIND_QDRANT_PORT + '"; using 6333.')
    }
}
$HealthUrl = 'http://127.0.0.1:8000/api/health'
$ManualSteps = 'Install and start Docker Desktop, then follow the manual steps in deployment\README.md (docker compose config, run alembic upgrade head, docker compose up -d, GET /api/health).'

$deployDir = (Get-Location).Path
$repoRoot = Split-Path -Parent $deployDir
$reportPath = Join-Path $repoRoot 'docs\spikes\docker-smoke.md'
$results = New-Object System.Collections.ArrayList
$commands = New-Object System.Collections.ArrayList
$profileText = 'default (backend, qdrant)'
$profileArgs = @()
if ($OllamaProfile) {
    $profileText = 'default + ollama'
    $profileArgs = @('--profile', 'ollama')
}
$dockerVersion = 'unknown'
$composeVersion = 'unknown'
$exitCode = 0
$upAttempted = $false

function Add-Result([string]$Step, [string]$Status, [string]$Detail) {
    [void]$results.Add([pscustomobject]@{ Step = $Step; Status = $Status; Detail = $Detail })
    Write-Host ("[{0}] {1}: {2}" -f $Status, $Step, $Detail)
}

function Add-Command([string]$Text) { [void]$commands.Add($Text) }

function Write-Report {
    $os = [System.Environment]::OSVersion.VersionString
    $lines = New-Object System.Collections.ArrayList
    [void]$lines.Add('')
    [void]$lines.Add(('## Run {0}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')))
    [void]$lines.Add('')
    [void]$lines.Add(('- OS: {0}' -f $os))
    [void]$lines.Add(('- Docker: {0}' -f $dockerVersion))
    [void]$lines.Add(('- Compose: {0}' -f $composeVersion))
    [void]$lines.Add(('- Profiles: {0}' -f $profileText))
    [void]$lines.Add(('- Qdrant host port: {0}' -f $QdrantPort))
    if ($QdrantPort -ne 6333) {
        [void]$lines.Add(('- Note: DOCUMIND_QDRANT_PORT={0} was set because the default host port 6333 was not used for this run (it may be held by another local project).' -f $QdrantPort))
    }
    [void]$lines.Add('- Commands:')
    foreach ($c in $commands) { [void]$lines.Add(('  - `{0}`' -f $c)) }
    [void]$lines.Add('')
    [void]$lines.Add('| Step | Result | Detail |')
    [void]$lines.Add('|---|---|---|')
    foreach ($r in $results) {
        $detail = ($r.Detail -replace '\|', '/') -replace '\r?\n', ' '
        [void]$lines.Add(('| {0} | {1} | {2} |' -f $r.Step, $r.Status, $detail))
    }
    [void]$lines.Add('')
    $dir = Split-Path -Parent $reportPath
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    if (-not (Test-Path $reportPath)) {
        Set-Content -Path $reportPath -Encoding ASCII -Value @(
            '# Docker smoke test results',
            '',
            'Written by deployment/scripts/smoke.ps1 (task 56.4). Each run appends a dated section below. Earlier sections are never overwritten.'
        )
    }
    Add-Content -Path $reportPath -Encoding ASCII -Value $lines
    Write-Host ('Report appended to {0}' -f $reportPath)
}

function Test-TcpConnect([string]$Address, [int]$Port, [int]$TimeoutSeconds) {
    # Returns 'connected', 'refused' or 'timeout'.
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($Address, $Port)
        try {
            $done = $task.Wait($TimeoutSeconds * 1000)
        } catch {
            return 'refused'
        }
        if (-not $done) { return 'timeout' }
        if ($client.Connected) { return 'connected' }
        return 'refused'
    } catch {
        return 'refused'
    } finally {
        $client.Close()
    }
}

try {
    # Step 1: docker version
    Add-Command 'docker version'
    $dockerOk = $false
    try {
        $out = & docker version --format '{{.Server.Version}}' 2>&1
        if ($LASTEXITCODE -eq 0 -and $out) { $dockerOk = $true; $dockerVersion = ("$out").Trim() }
    } catch {
        $dockerOk = $false
    }
    if (-not $dockerOk) {
        Add-Result '1 docker version' 'FAIL' ('Docker is missing or the engine is not running. ' + $ManualSteps)
        $exitCode = 2
        return
    }
    $cv = & docker compose version --short 2>&1
    if ($LASTEXITCODE -eq 0) { $composeVersion = ("$cv").Trim() }
    Add-Result '1 docker version' 'PASS' ('server ' + $dockerVersion + ', compose ' + $composeVersion)

    # Step 2: docker compose config, loopback-only ports
    Add-Command ('docker compose ' + ($profileArgs -join ' ') + ' config --format json')
    $cfgText = & docker compose @profileArgs config --format json 2>&1
    if ($LASTEXITCODE -ne 0) {
        Add-Result '2 compose config' 'FAIL' ("docker compose config exited " + $LASTEXITCODE + ": " + (("$cfgText") -replace '\r?\n', ' '))
        $exitCode = 1
        return
    }
    $bad = @()
    $seen = @()
    try {
        $cfg = ($cfgText -join "`n") | ConvertFrom-Json
        foreach ($svc in $cfg.services.PSObject.Properties) {
            foreach ($p in @($svc.Value.ports)) {
                if ($null -eq $p) { continue }
                $seen += ('{0}:{1}:{2}' -f $svc.Name, $p.host_ip, $p.published)
                if ($p.host_ip -ne '127.0.0.1') { $bad += ('{0} publishes {1} on "{2}"' -f $svc.Name, $p.published, $p.host_ip) }
            }
        }
    } catch {
        $bad += ('could not parse resolved config: ' + $_.Exception.Message)
    }
    if ($bad.Count -gt 0 -or $seen.Count -eq 0) {
        Add-Result '2 compose config' 'FAIL' ('ports not loopback-only: ' + ($bad -join '; '))
        $exitCode = 1
        return
    }
    Add-Result '2 compose config' 'PASS' ('exit 0; loopback-only ports: ' + ($seen -join ', '))

    # Step 3: migrate, then docker compose up -d, every service running within 120 s
    if ($OllamaProfile) {
        $listener = $null
        try { $listener = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction Stop } catch { $listener = $null }
        if ($listener) {
            Add-Result '3 compose up' 'FAIL' 'Port 11434 is already in use on the host (probably the native Ollama). Stop it or run without -OllamaProfile.'
            $exitCode = 1
            return
        }
    }
    Add-Command 'docker compose run --rm backend alembic upgrade head'
    $mig = & docker compose @profileArgs run --rm backend alembic upgrade head 2>&1
    if ($LASTEXITCODE -ne 0) {
        Add-Result '3 compose up' 'FAIL' ('alembic upgrade head exited ' + $LASTEXITCODE + ': ' + ((("$mig") -replace '\r?\n', ' ')))
        $exitCode = 1
        return
    }
    Add-Command ('docker compose ' + ($profileArgs -join ' ') + ' up -d')
    $upAttempted = $true
    $upOut = & docker compose @profileArgs up -d 2>&1
    if ($LASTEXITCODE -ne 0) {
        Add-Result '3 compose up' 'FAIL' ('docker compose up -d exited ' + $LASTEXITCODE + ': ' + ((("$upOut") -replace '\r?\n', ' ')))
        $exitCode = 1
        return
    }
    $expected = @(& docker compose @profileArgs config --services 2>$null | Where-Object { $_ })
    $deadline = (Get-Date).AddSeconds($StartupLimitSeconds)
    $notRunning = $expected
    while ((Get-Date) -lt $deadline) {
        $psText = & docker compose @profileArgs ps --all --format json 2>$null
        $running = @()
        foreach ($line in @($psText)) {
            if (-not $line) { continue }
            try {
                foreach ($item in @($line | ConvertFrom-Json)) {
                    if ($item.State -eq 'running') { $running += $item.Service }
                }
            } catch { }
        }
        $notRunning = @($expected | Where-Object { $running -notcontains $_ })
        if ($notRunning.Count -eq 0) { break }
        Start-Sleep -Seconds 2
    }
    if ($notRunning.Count -gt 0) {
        Add-Result '3 compose up' 'FAIL' ('not running after ' + $StartupLimitSeconds + ' s: ' + ($notRunning -join ', '))
        $exitCode = 1
        return
    }
    Add-Result '3 compose up' 'PASS' ('migrated, then all services running within ' + $StartupLimitSeconds + ' s: ' + ($expected -join ', '))

    # Step 4: poll /api/health every 2 s for at most 120 s
    Add-Command ('GET ' + $HealthUrl)
    $deadline = (Get-Date).AddSeconds($HealthLimitSeconds)
    $health = $null
    $lastError = ''
    while ((Get-Date) -lt $deadline) {
        try {
            $health = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 5 -UseBasicParsing
            if ($health -and $health.services) { break }
            $health = $null
        } catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Seconds $HealthIntervalSeconds
    }
    $healthOk = $false
    $ollamaState = 'unknown'
    if ($health) {
        $missing = @('backend', 'database', 'ollama', 'vector_store' | Where-Object { -not $health.services.$_ })
        if ($missing.Count -eq 0) {
            $healthOk = $true
            $ollamaState = $health.services.ollama
            Add-Result '4 health' 'PASS' ('status ' + $health.status + '; backend=' + $health.services.backend + ', database=' + $health.services.database + ', ollama=' + $health.services.ollama + ', vector_store=' + $health.services.vector_store)
        } else {
            Add-Result '4 health' 'FAIL' ('missing service status: ' + ($missing -join ', '))
        }
    } else {
        Add-Result '4 health' 'FAIL' ('no valid response within ' + $HealthLimitSeconds + ' s. Last error: ' + $lastError)
    }
    if (-not $healthOk) { $exitCode = 1 }

    # Step 5: loopback-only binding
    Add-Command 'Get-NetIPAddress; TcpClient.Connect(<non-loopback address>, <Qdrant port, default 6333> [and 11434]) with a 3 s timeout'
    $addr = $null
    try {
        $addr = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
            Select-Object -First 1 -ExpandProperty IPAddress
    } catch {
        $addr = $null
    }
    $loop6333 = Test-TcpConnect '127.0.0.1' $QdrantPort $ConnectTimeoutSeconds
    if (-not $addr) {
        Add-Result '5 loopback-only' 'NOT TESTABLE' ('No non-loopback IPv4 address on this machine (only 127.0.0.0/8 or 169.254.0.0/16); 127.0.0.1:' + $QdrantPort + ' is ' + $loop6333 + '. Nothing was verified for external binding.')
    } else {
        $ports = @($QdrantPort)
        $ollamaListening = $false
        try { $ollamaListening = [bool](Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction Stop) } catch { }
        if ($OllamaProfile -or $ollamaListening -or $ollamaState -eq 'available') { $ports += 11434 }
        $problems = @()
        $notes = @()
        foreach ($port in $ports) {
            $r = Test-TcpConnect $addr $port $ConnectTimeoutSeconds
            $notes += ('{0}:{1} {2}' -f $addr, $port, $r)
            if ($r -eq 'connected') { $problems += ('{0}:{1} accepted a connection' -f $addr, $port) }
        }
        if ($loop6333 -ne 'connected') { $problems += ('127.0.0.1:' + $QdrantPort + ' did not accept a connection (' + $loop6333 + ')') }
        $notes += ('127.0.0.1:' + $QdrantPort + ' ' + $loop6333)
        if ($problems.Count -eq 0) {
            Add-Result '5 loopback-only' 'PASS' ($notes -join '; ')
        } else {
            Add-Result '5 loopback-only' 'FAIL' (($problems -join '; ') + ' [' + ($notes -join '; ') + ']')
            $exitCode = 1
        }
    }
} finally {
    # Step 6: docker compose down, always
    if ($upAttempted) {
        Add-Command ('docker compose ' + ($profileArgs -join ' ') + ' down')
        $downOut = & docker compose @profileArgs down 2>&1
        if ($LASTEXITCODE -eq 0) {
            Add-Result '6 compose down' 'PASS' 'stack stopped'
        } else {
            Add-Result '6 compose down' 'FAIL' ('exit ' + $LASTEXITCODE + ': ' + ((("$downOut") -replace '\r?\n', ' ')))
            if ($exitCode -eq 0) { $exitCode = 1 }
        }
    } else {
        Add-Result '6 compose down' 'NOT TESTABLE' 'The stack was never started, so there was nothing to bring down.'
    }
    try { Write-Report } catch { Write-Host ('Could not write the report: ' + $_.Exception.Message) }
    # Early "return" statements above leave the try block; exit here so the code is always set.
    exit $exitCode
}
