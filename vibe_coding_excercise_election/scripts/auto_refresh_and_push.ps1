param(
    [ValidateSet("baseline", "yes_surge")]
    [string]$Scenario = "baseline",
    [int]$IntervalMinutes = 5,
    [switch]$RunOnce
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-PythonCommand {
    if (Get-Command python -ErrorAction SilentlyContinue) { return "python" }
    if (Get-Command py -ErrorAction SilentlyContinue) { return "py -3" }
    throw "Python non trovato nel PATH."
}

function Invoke-RefreshCycle {
    $pythonCmd = Get-PythonCommand
    Write-Host "[$(Get-Date -Format s)] Refresh scenario: $Scenario"

    Invoke-Expression "$pythonCmd scripts\refresh_dashboard_once.py --scenario $Scenario"

    $pathsToStage = @(
        "data_processed/dashboard",
        "data_processed/forecast_pre_election",
        "data_processed/nowcast_test",
        "index.html",
        "app.js",
        "styles.css"
    )

    git add -- $pathsToStage

    $status = git status --short -- $pathsToStage
    if (-not $status) {
        Write-Host "Nessuna modifica da committare."
        return
    }

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    git commit -m "Auto refresh dashboard ($Scenario) $timestamp"
    git push origin HEAD
}

if ($RunOnce) {
    Invoke-RefreshCycle
    exit 0
}

while ($true) {
    try {
        Invoke-RefreshCycle
    }
    catch {
        Write-Host "Errore nel refresh: $($_.Exception.Message)"
    }

    Start-Sleep -Seconds ($IntervalMinutes * 60)
}
