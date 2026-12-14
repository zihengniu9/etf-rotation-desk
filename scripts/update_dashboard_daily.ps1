param(
  [ValidateSet("Morning", "Intraday", "Close", "Full", "Financials", "PublishOnly")]
  [string]$Mode = "Full",
  [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$Python = "",
  [string]$ShorttermRoot = "C:\Users\69449\WorkBuddy\2026-08-22-20-19-58\dashboard",
  [string]$TunnelProxy = "http://127.0.0.1:7897",
  [switch]$LatestClose,
  [switch]$Push
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$env:GIT_TERMINAL_PROMPT = "0"
$env:GCM_INTERACTIVE = "never"
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()

$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
if (-not $Python) {
  $bundledPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
  $Python = if (Test-Path -LiteralPath $bundledPython) { $bundledPython } else { "python" }
}
$LogDir = Join-Path $ProjectRoot "outputs"
$LogPath = Join-Path $LogDir "dashboard_daily_update.log"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $ProjectRoot
$script:StepFailures = [System.Collections.Generic.List[string]]::new()
$script:StepResults = @{}

function Write-RunLog([string]$Message) {
  $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
  $line | Tee-Object -FilePath $LogPath -Append
}

function Get-RequiredEnvironment([string]$Name) {
  $value = [Environment]::GetEnvironmentVariable($Name, "Process")
  if (-not $value) { $value = [Environment]::GetEnvironmentVariable($Name, "User") }
  if (-not $value) { throw "$Name is not configured in the process or user environment" }
  [Environment]::SetEnvironmentVariable($Name, $value, "Process")
}

function Invoke-Step([string]$Label, [string]$File, [string[]]$Arguments, [int]$TimeoutSeconds = 1200) {
  Write-RunLog "START $Label"
  $stepLog = Join-Path $LogDir ("dashboard_step_" + ($Label -replace '[^a-zA-Z0-9]+', '_') + ".log")
  try {
    & $Python "scripts/run_dashboard_step.py" --log $stepLog --timeout $TimeoutSeconds -- $File @Arguments
    $exitCode = $LASTEXITCODE
  } catch {
    $exitCode = 1
    Write-RunLog "FAILED $Label launcher: $($_.Exception.Message); continuing other modules"
  }
  $script:StepResults[$Label] = $exitCode -eq 0
  if ($exitCode -ne 0) {
    # Keep independent modules moving so a transient failure cannot prevent
    # fresh outputs from being published. The task still returns failure after
    # publication, allowing Task Scheduler to retry the run.
    $script:StepFailures.Add("$Label (exit=$exitCode)")
    Write-RunLog "FAILED $Label failed with exit=$exitCode; continuing other modules"
    return
  }
  Write-RunLog "DONE  $Label"
  return
}

function Invoke-GitPublish {
  & $Python "scripts/publish_dashboard.py" --root $ProjectRoot | ForEach-Object { Write-RunLog "$_" }
  if ($LASTEXITCODE -ne 0) { throw "Isolated git publish failed with exit=$LASTEXITCODE" }
}

function Test-Tunnel {
  $uri = [uri]$TunnelProxy
  $probe = Test-NetConnection $uri.Host -Port $uri.Port -WarningAction SilentlyContinue
  if (-not $probe.TcpTestSucceeded) { throw "tun tunnel is not listening at $TunnelProxy" }
  $status = & curl.exe --proxy $TunnelProxy --ssl-no-revoke --connect-timeout 15 --max-time 30 -sS -o NUL -w "%{http_code}" https://openapi.iwencai.com
  if ($LASTEXITCODE -ne 0 -or -not $status -or $status -eq "000") {
    throw "tun HTTPS verification failed at $TunnelProxy (status=$status)"
  }
  Write-RunLog "tun verified via HTTPS (endpoint status=$status)"
}

function Get-HongKongDate {
  $tz = [TimeZoneInfo]::FindSystemTimeZoneById("China Standard Time")
  return [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $tz).Date
}

function Invoke-Morning([string]$TargetDate) {
  $signal = Join-Path $ShorttermRoot "signal_0925.py"
  if (-not (Test-Path -LiteralPath $signal)) { throw "short-term signal generator not found: $signal" }
  Invoke-Step "short-term 09:25 signal" $Python @($signal, "--date", $TargetDate)
  Invoke-Step "news signal" $Python @("scripts/update_news_signal.py")
  Invoke-Step "market watch overseas" $Python @("scripts/update_market_watch.py", "--overseas") 180
  Invoke-Step "dashboard status" $Python @("scripts/build_dashboard_status.py")
  Invoke-Step "static site build" $Python @("scripts/build_static_site.py")
}

function Invoke-Intraday([string]$TargetDate) {
  Invoke-Step "ETF rotation" "powershell.exe" @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts/update_etf_data.ps1",
    "-ProjectRoot", $ProjectRoot, "-Python", $Python, "-MaxAttempts", "3"
  )
  Invoke-Step "industry mainline" $Python @("scripts/update_industry_data.py", "--refresh", "--as-of", $TargetDate)
  Invoke-Step "industry stock roles" $Python @("scripts/update_industry_stock_roles.py")
  Invoke-Step "news signal" $Python @("scripts/update_news_signal.py")
  Invoke-Step "dashboard status" $Python @("scripts/build_dashboard_status.py")
  Invoke-Step "static site build" $Python @("scripts/build_static_site.py")
}

function Invoke-Financials([string]$TargetDate) {
  foreach ($module in @("growth", "dividend")) {
    $needed = ((& $Python "scripts/financial_data.py" --needed $module --as-of $TargetDate) -join "").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Financial freshness check failed: $module" }
    if ($needed -eq "no") { Write-RunLog "SKIP $module already updated to $TargetDate"; continue }
    if ($module -eq "growth") {
      Invoke-Step "growth current finance" $Python @("scripts/update_growth_factor.py", "--as-of", $TargetDate) -TimeoutSeconds 600
      if ($script:StepResults["growth current finance"]) {
        Invoke-Step "growth factor snapshot" $Python @("scripts/run_growth_factor_analysis.py", "--as-of", $TargetDate) -TimeoutSeconds 600
      } else {
        $script:StepResults["growth factor snapshot"] = $false
        Write-RunLog "SKIP growth snapshot: current finance failed; old data must not be relabeled"
      }
      $succeeded = $script:StepResults["growth factor snapshot"]
    } else {
      Invoke-Step "dividend quality" $Python @("scripts/update_dividend_factor.py", "--as-of", $TargetDate) -TimeoutSeconds 600
      $succeeded = $script:StepResults["dividend quality"]
    }
    $result = if ($succeeded) { "ok" } else { "error" }
    & $Python "scripts/financial_data.py" --record $module --as-of $TargetDate --result $result
    if ($LASTEXITCODE -ne 0) { Write-RunLog "WARN financial attempt record failed: $module" }
  }
  Invoke-Step "dashboard status" $Python @("scripts/build_dashboard_status.py")
}

function Invoke-Close([string]$TargetDate) {
  Invoke-Financials $TargetDate
  if ($Push) {
    try { Push-Outputs $TargetDate "Financials" } catch {
      $script:StepFailures.Add("financial checkpoint publication")
      Write-RunLog "FAILED financial checkpoint publication; continuing other modules"
    }
  }
  $signal = Join-Path $ShorttermRoot "signal_0925.py"
  $reviewClose = Join-Path $ShorttermRoot "review_close.py"
  $buildFactors = Join-Path $ShorttermRoot "research\build_factors.py"
  if (-not (Test-Path -LiteralPath $signal)) { throw "short-term signal generator not found: $signal" }
  if (-not (Test-Path -LiteralPath $reviewClose)) { throw "short-term close reviewer not found: $reviewClose" }
  if (-not (Test-Path -LiteralPath $buildFactors)) { throw "short-term factor builder not found: $buildFactors" }

  # The factor builder requires the same-day 09:25 signal. A task installed
  # after the morning trigger, a sleeping PC, or a missed run used to abort the
  # entire close pipeline here. Try one same-day catch-up; if the provider no
  # longer exposes auction fields after close, continue with close-only data.
  $signalDate = $TargetDate.Replace("-", "")
  $signalPath = Join-Path $ShorttermRoot "signals\signal_$signalDate.json"
  if (-not (Test-Path -LiteralPath $signalPath)) {
    Invoke-Step "short-term signal catch-up" $Python @($signal, "--date", $TargetDate)
  }
  $hasShorttermSignal = Test-Path -LiteralPath $signalPath
  if ($hasShorttermSignal) {
    # Windows PowerShell may decode UTF-8 JSON with the local code page. Read
    # the status through Python so Chinese payloads cannot abort the close run.
    $signalStatus = ((& $Python -c "import json,sys; print(json.load(open(sys.argv[1], encoding='utf-8')).get('status', ''))" $signalPath) -join "").Trim()
    if ($LASTEXITCODE -eq 0) {
      $hasShorttermSignal = $signalStatus -eq "ok"
    } else {
      $hasShorttermSignal = $false
      Write-RunLog "WARN  same-day signal JSON could not be decoded; close-only modules will continue"
    }
  }
  if (-not $hasShorttermSignal) {
    Write-RunLog "WARN  same-day 09:25 signal unavailable; close-only modules will continue and auction-dependent factors will stay stale"
  }

  Invoke-Step "short-term close review" $Python @($reviewClose, "--date", $TargetDate, "--force")
  if ($hasShorttermSignal) {
    Invoke-Step "short-term close factors" $Python @($buildFactors, "--date", $TargetDate)
  } else {
    Write-RunLog "SKIP  short-term close factors (missing same-day 09:25 signal)"
  }
  Invoke-Step "latest market review" $Python @("scripts/update_latest_review.py", "--as-of", $TargetDate)
  Invoke-Step "trend current cross-section" $Python @(
    "scripts/run_wencai_trend_analysis.py", "--as-of", $TargetDate,
    "--history-input", "outputs/trend_history.csv.gz"
  )
  Invoke-Step "short-term close factor" $Python @("scripts/build_shortterm_close_factor.py", "--as-of", $TargetDate)
  Invoke-Step "industry mainline" $Python @("scripts/update_industry_data.py", "--refresh", "--as-of", $TargetDate)
  Invoke-Step "industry stock roles" $Python @("scripts/update_industry_stock_roles.py")
  Invoke-Step "ETF rotation" "powershell.exe" @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts/update_etf_data.ps1",
    "-ProjectRoot", $ProjectRoot, "-Python", $Python, "-MaxAttempts", "3"
  )
  Invoke-Step "short-term live snapshot" $Python @("scripts/build_shortterm_live.py")
  Invoke-Step "short-term rule plan" $Python @("scripts/build_shortterm_plan.py")
  Invoke-Step "news signal" $Python @("scripts/update_news_signal.py")
  Invoke-Step "market watch" $Python @("scripts/update_market_watch.py") 480
  Invoke-Step "dashboard status" $Python @("scripts/build_dashboard_status.py")
  Invoke-Step "static site build" $Python @("scripts/build_static_site.py")
}

function Push-Outputs([string]$TargetDate, [string]$RunMode) {
  Write-RunLog "START git publish"
  & git add -- outputs
  if ($LASTEXITCODE -ne 0) { throw "git add outputs failed" }
  & git diff --cached --quiet -- outputs
  if ($LASTEXITCODE -eq 0) {
    Write-RunLog "No new output changes; retrying any previously unpublished commits"
  } elseif ($LASTEXITCODE -eq 1) {
    & git -c user.name="AI Stock Dashboard Bot" -c user.email="dashboard-bot@users.noreply.github.com" commit --only -m "Update dashboard data $TargetDate ($($RunMode.ToLowerInvariant()))" -- outputs
    if ($LASTEXITCODE -ne 0) { throw "git commit outputs failed" }
  } else {
    throw "git diff failed"
  }
  Invoke-GitPublish
  Write-RunLog "DONE  git publish"
}

$lockBytes = [System.Text.Encoding]::UTF8.GetBytes($ProjectRoot.ToLowerInvariant())
$lockHash = [System.Security.Cryptography.SHA256]::Create().ComputeHash($lockBytes)
$lockName = "Local\AIStockDashboard-" + [BitConverter]::ToString($lockHash).Replace("-", "")
$runMutex = [System.Threading.Mutex]::new($false, $lockName)
$ownsMutex = $false
try {
  try { $ownsMutex = $runMutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
  if (-not $ownsMutex) {
    Write-RunLog "SKIP another dashboard update is running"
    exit 75
  }
  Write-RunLog "dashboard update mode=$Mode"
  if ($Push) {
    & $Python -c "import sys; sys.path.insert(0, 'scripts'); from pathlib import Path; from publish_dashboard import assert_ready; assert_ready(Path.cwd())"
    if ($LASTEXITCODE -ne 0) { throw "Git is not ready; outputs left intact" }
  }
  if ($Mode -eq "PublishOnly") {
    if (-not $Push) { throw "PublishOnly requires -Push" }
    Push-Outputs "saved-snapshot" $Mode
    exit 0
  }
  $target = Get-HongKongDate
  $targetDate = $target.ToString("yyyy-MM-dd")
  if ($LatestClose) {
    if ($Mode -ne "Close") { throw "LatestClose is valid only for a close backfill" }
    $latest = ((& $Python "scripts/financial_data.py") -join "").Trim()
    if ($LASTEXITCODE -ne 0 -or $latest -notmatch '^\d{4}-\d{2}-\d{2}$') { throw "Cannot determine latest completed trading day" }
    $todayStatus = ((& $Python "scripts/build_dashboard_status.py" --check-trading-day $targetDate) -join "").Trim()
    if ($LASTEXITCODE -ne 0 -or ($latest -ne $targetDate -and $todayStatus -ne "closed")) { throw "Refusing to mix live trading-session quotes with an earlier close" }
    $targetDate = $latest
    Write-RunLog "Backfilling latest completed session $targetDate"
  }
  $calendarStatus = ((& $Python "scripts/build_dashboard_status.py" --check-trading-day $targetDate) -join "").Trim()
  if ($LASTEXITCODE -ne 0) { throw "Trading calendar check failed; no market-data mutation" }
  if ($calendarStatus -eq "closed") {
    Write-RunLog "Exchange closed on $targetDate; no market-data mutation"
    exit 0
  }
  if ($calendarStatus -ne "trading") { throw "Unexpected trading calendar status: $calendarStatus" }
  Get-RequiredEnvironment "IWENCAI_API_KEY"
  $baseUrl = [Environment]::GetEnvironmentVariable("IWENCAI_BASE_URL", "Process")
  if (-not $baseUrl) { $baseUrl = [Environment]::GetEnvironmentVariable("IWENCAI_BASE_URL", "User") }
  if (-not $baseUrl) { $baseUrl = "https://openapi.iwencai.com" }
  $env:IWENCAI_BASE_URL = $baseUrl
  $env:HTTPS_PROXY = $TunnelProxy
  $env:HTTP_PROXY = $TunnelProxy
  $env:PYTHONPATH = Join-Path $ProjectRoot "src"
  $env:PYTHONIOENCODING = "utf-8"
  $env:PYTHONUTF8 = "1"
  Test-Tunnel

  if ($Mode -eq "Financials") {
    $financialDate = ((& $Python "scripts/financial_data.py") -join "").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Financial target date check failed" }
    Invoke-Financials $financialDate
  }
  if ($Mode -in @("Morning", "Full")) { Invoke-Morning $targetDate }
  if ($Mode -eq "Intraday") { Invoke-Intraday $targetDate }
  if ($Mode -in @("Close", "Full")) { Invoke-Close $targetDate }
  if ($Push) { Push-Outputs $targetDate $Mode }
  if ($StepFailures.Count -gt 0) {
    $failureSummary = $StepFailures -join "; "
    Write-RunLog "dashboard update published with step failures: $failureSummary"
    throw "dashboard update had step failures: $failureSummary"
  }
  Write-RunLog "dashboard update completed"
} catch {
  Write-RunLog ("FAILED " + $_.Exception.Message)
  throw
} finally {
  if ($ownsMutex) { $runMutex.ReleaseMutex() }
  $runMutex.Dispose()
}
