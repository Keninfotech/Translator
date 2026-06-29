$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = Join-Path $projectRoot "venv\Scripts\python.exe"
$logDir = Join-Path $projectRoot "run"
$outLog = Join-Path $logDir "server.out.log"
$errLog = Join-Path $logDir "server.err.log"

function Test-AppHealth {
  param([int]$Port)

  try {
    $response = Invoke-RestMethod -Uri "http://localhost:$Port/health" -TimeoutSec 2
    return $response.status -eq "ok" -and $null -ne $response.models_loaded
  } catch {
    return $false
  }
}

function Find-RunningPort {
  foreach ($port in 8000..8019) {
    if (Test-AppHealth -Port $port) {
      return $port
    }
  }
  return $null
}

if (-not (Test-Path $pythonExe)) {
  throw "Virtual environment not found at $pythonExe"
}

$existingPort = Find-RunningPort
if ($existingPort) {
  Write-Host "App already running at http://localhost:$existingPort/"
  Start-Process "http://localhost:$existingPort/"
  Start-Sleep -Seconds 2
  exit 0
}

New-Item -ItemType Directory -Force -Path $logDir | Out-Null

Start-Process `
  -FilePath $pythonExe `
  -ArgumentList "server.py" `
  -WorkingDirectory $projectRoot

for ($i = 0; $i -lt 90; $i++) {
  Start-Sleep -Seconds 1
  $port = Find-RunningPort
  if ($port) {
    Write-Host "App running at http://localhost:$port/"
    Start-Process "http://localhost:$port/"
    Start-Sleep -Seconds 2
    exit 0
  }
}

Write-Host "The server did not become ready in time."
Write-Host "Check logs:"
Write-Host "  $outLog"
Write-Host "  $errLog"
exit 1
