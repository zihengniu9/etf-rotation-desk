param(
  [ValidateSet("Morning", "Intraday", "Close", "Full", "PublishOnly")]
  [string]$Mode = "Full",
  [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$Python = "",
  [string]$ShorttermRoot = "C:\Users\69449\WorkBuddy\2026-08-22-20-19-58\dashboard",
  [string]$TunnelProxy = "http://127.0.0.1:7897",
  [switch]$LatestClose,
  [switch]$Scheduled,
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
  Write-Output $line
  try { [IO.File]::AppendAllText($LogPath, $line + [Environment]::NewLine, [Text.Encoding]::Unicode) }
  catch { Write-Warning "Shared log busy; output retained in task log" }
}

function Get-RequiredEnvironment([string]$Name) {
  $value = [Environment]::GetEnvironmentVariable($Name, "Process")
  if (-not $value) { $value = [Environment]::GetEnvironmentVariable($Name, "User") }
  if (-not $value) { throw "$Name is not configured in the process or user environment" }
  [Environment]::SetEnvironmentVariable($Name, $value, "Process")
}

function Invoke-Step([string]$Label, [string]$File, [string[]]$Arguments, [int]$TimeoutSeconds = 1200) {
  if (!$script:MarketReady -and $Label -notin @("news signal", "market watch overseas", "dashboard status", "static site build")) {
    $script:StepResults[$Label] = $false
    Write-RunLog "SKIP $Label (market connection unavailable)"
    return
  }
  $stepLog = Join-Path $LogDir ("dashboard_step_" + ($Label -replace '[^a-zA-Z0-9]+', '_') + ".log")
  $attempts = if ($Label -eq "ETF rotation") { 1 } else { 2 }
  foreach ($attempt in 1..$attempts) {
    Write-RunLog "START $Label ($attempt/$attempts)"
    try {
      & $Python "scripts/run_dashboard_step.py" --log $stepLog --timeout $TimeoutSeconds -- $File @Arguments
      $exitCode = $LASTEXITCODE
    } catch {
      $exitCode = 1
      Write-RunLog "FAILED $Label launcher: $($_.Exception.Message); continuing other modules"
    }
    if ($exitCode -eq 0) { break }
    if ($attempt -lt $attempts) { Start-Sleep -Seconds 10 }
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
  Invoke-Step "short-term 09:25 signal" $Python @($signal, "--date", $TargetDate)
  Invoke-Step "news signal" $Python @("scripts/update_news_signal.py")
  Invoke-Step "market watch overseas" $Python @("scripts/update_market_watch.py", "--overseas") 180
}

function Invoke-Intraday([string]$TargetDate) {
  Invoke-Step "ETF rotation" "powershell.exe" @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts/update_etf_data.ps1",
    "-ProjectRoot", $ProjectRoot, "-Python", $Python, "-MaxAttempts", "3"
  )
  Invoke-Step "industry mainline" $Python @("scripts/update_industry_data.py", "--refresh", "--as-of", $TargetDate)
  Invoke-Step "industry stock roles" $Python @("scripts/update_industry_stock_roles.py")
  Invoke-Step "news signal" $Python @("scripts/update_news_signal.py")
}

function Get-ClosePlan([string]$TargetDate) {
  $due = ((& $Python "scripts/build_dashboard_status.py" --close-plan $TargetDate) -join "").Trim()
  if ($LASTEXITCODE -ne 0) { throw "Cannot determine missing close inputs" }
  if ($due) { $due.Split(",") }
}

function Invoke-Close([string]$TargetDate) {
  $due = @(Get-ClosePlan $TargetDate)
  Write-RunLog "Close missing inputs: $($due -join ',')"
  if (!$due.Count) { return }
  if ($due -contains "review") {
    Invoke-Step "latest market review" $Python @("scripts/update_latest_review.py", "--as-of", $TargetDate)
  }
  if ($due -contains "industry") {
    Invoke-Step "industry mainline" $Python @("scripts/update_industry_data.py", "--refresh", "--as-of", $TargetDate)
    Invoke-Step "industry stock roles" $Python @("scripts/update_industry_stock_roles.py")
  }
  if ($due -contains "short") {
    $signalPath = Join-Path $ShorttermRoot ("signals\signal_" + $TargetDate.Replace("-", "") + ".json")
    if (Test-Path -LiteralPath $signalPath) {
      $status = (& $Python -c "import json,sys; print(json.load(open(sys.argv[1],encoding='utf-8')).get('status',''))" $signalPath)
      if ($status -eq "ok") {
        Invoke-Step "short-term close review" $Python @((Join-Path $ShorttermRoot "review_close.py"), "--date", $TargetDate, "--force")
        Invoke-Step "short-term close factors" $Python @((Join-Path $ShorttermRoot "research\build_factors.py"), "--date", $TargetDate)
      }
    }
    # Closing factors depend on a complete review, dated R60 data and the stock hot list.
    # A missed auction must not prevent these independent closing inputs being collected.
    Invoke-Step "short-term market" $Python @("scripts/collect_shortterm_market.py", "--as-of", $TargetDate) 420
    if ($script:StepResults["short-term market"] -and
        $script:StepResults["industry stock roles"] -ne $false -and
        $script:StepResults["latest market review"] -ne $false) {
      Invoke-Step "short-term close factor" $Python @(
        "scripts/build_shortterm_close_factor.py", "--as-of", $TargetDate,
        "--trend-current", "outputs/shortterm_market.csv.gz", "--require-market"
      )
      if ($script:StepResults["short-term close factor"]) {
        Invoke-Step "short-term live snapshot" $Python @("scripts/build_shortterm_live.py")
        Invoke-Step "short-term rule plan" $Python @("scripts/build_shortterm_plan.py")
      }
    }
  }
  if ($due -contains "news") { Invoke-Step "news signal" $Python @("scripts/update_news_signal.py") 180 }
  if ($due -contains "watch") { Invoke-Step "market watch" $Python @("scripts/update_market_watch.py") 480 }
  if ($due -contains "etf") {
    Invoke-Step "ETF rotation" "powershell.exe" @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts/update_etf_data.ps1",
      "-ProjectRoot", $ProjectRoot, "-Python", $Python, "-MaxAttempts", "3"
    )
  }
  $remaining = @(Get-ClosePlan $TargetDate)
  if ($remaining.Count) { $script:StepFailures.Add("Missing close inputs: $($remaining -join ',')") }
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
  $wait = if ($Mode -eq "Close") { 1800 } else { 360 }
  try { $ownsMutex = $runMutex.WaitOne([TimeSpan]::FromSeconds($wait)) } catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
  if (-not $ownsMutex) {
    Write-Warning "Another dashboard update still running; scheduler will retry"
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
  $nowCN = [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, [TimeZoneInfo]::FindSystemTimeZoneById("China Standard Time"))
  $minutes = $nowCN.Hour * 60 + $nowCN.Minute
  if ($Scheduled -and (($Mode -eq "Close" -and $minutes -lt 980) -or
      ($Mode -eq "Morning" -and ($minutes -lt 565 -or $minutes -ge 930)) -or
      ($Mode -eq "Intraday" -and ($minutes -lt 570 -or $minutes -ge 930)))) {
    Write-RunLog "SKIP missed trigger outside its session"
    exit 0
  }
  $env:HTTPS_PROXY = $TunnelProxy
  $env:HTTP_PROXY = $TunnelProxy
  $env:PYTHONPATH = Join-Path $ProjectRoot "src"
  $env:PYTHONIOENCODING = "utf-8"
  $env:PYTHONUTF8 = "1"
  if ($Mode -eq "Close" -and @(Get-ClosePlan $targetDate).Count -eq 0) {
    Write-RunLog "No missing close data; check unpublished work only"
    if ($Push) { Push-Outputs $targetDate $Mode }
    exit 0
  }
  $baseUrl = [Environment]::GetEnvironmentVariable("IWENCAI_BASE_URL", "Process")
  if (-not $baseUrl) { $baseUrl = [Environment]::GetEnvironmentVariable("IWENCAI_BASE_URL", "User") }
  if (-not $baseUrl) { $baseUrl = "https://openapi.iwencai.com" }
  $env:IWENCAI_BASE_URL = $baseUrl
  $script:MarketReady = $false
  try {
    Get-RequiredEnvironment "IWENCAI_API_KEY"
    foreach ($attempt in 1..3) {
      try { Test-Tunnel; $script:MarketReady = $true; break }
      catch { if ($attempt -eq 3) { throw }; Start-Sleep -Seconds 10 }
    }
  } catch {
    $script:StepFailures.Add("Market connection unavailable")
    Write-RunLog "FAILED market prerequisite: $($_.Exception.Message); continuing independent sources"
  }
  if ($Mode -in @("Morning", "Full")) { Invoke-Morning $targetDate }
  if ($Mode -eq "Intraday") { Invoke-Intraday $targetDate }
  if ($Mode -in @("Close", "Full")) { Invoke-Close $targetDate }
  Invoke-Step "dashboard status" $Python @("scripts/build_dashboard_status.py")
  Invoke-Step "static site build" $Python @("scripts/build_static_site.py")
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
