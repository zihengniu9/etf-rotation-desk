import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows scheduler integration")
class CloseRunnerTests(unittest.TestCase):
    def test_partial_retry_keeps_independent_sources_and_skips_retired_steps(self):
        with tempfile.TemporaryDirectory() as directory:
            source = str(ROOT / "scripts" / "update_dashboard_daily.ps1").replace("'", "''")
            script = f"""
$ErrorActionPreference='Stop'
$ShorttermRoot=(Get-Location).Path
$Python='python.exe'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile('{source}',[ref]$tokens,[ref]$errors)
if ($errors.Count) {{ throw 'Invalid PowerShell' }}
$function=$ast.FindAll({{param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Invoke-Close'}},$true)[0]
Invoke-Expression $function.Extent.Text
$script:StepResults=@{{}}
$script:StepFailures=[System.Collections.Generic.List[string]]::new()
$script:Calls=[System.Collections.Generic.List[string]]::new()
function Write-RunLog([string]$Message) {{}}
function Get-ClosePlan([string]$day) {{ 'review','short','news','watch' }}
function Invoke-Step([string]$Label,[string]$File,[string[]]$Arguments,[int]$TimeoutSeconds) {{
  $script:Calls.Add($Label)
  $script:StepResults[$Label]=$Label -ne 'latest market review'
}}
Invoke-Close '2026-10-29'
if (!$script:StepFailures.Count) {{ throw 'Open gaps were ignored' }}
ConvertTo-Json -InputObject @($script:Calls)
"""
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                    cwd=directory, capture_output=True, text=True, timeout=60,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [
                "latest market review", "short-term market", "news signal", "market watch",
            ])


if __name__ == "__main__":
    unittest.main()
