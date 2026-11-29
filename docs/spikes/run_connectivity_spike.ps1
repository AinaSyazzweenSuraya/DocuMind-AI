# Throwaway runner for task 1.9. Runs all four scenarios, writes paddleocr_connectivity_out.txt
$py = Join-Path $PSScriptRoot "..\..\backend\.venv-spike\Scripts\python.exe"
$out = Join-Path $PSScriptRoot "paddleocr_connectivity_out.txt"
Set-Content $out ""
$ErrorActionPreference = "Continue"
foreach ($args_ in @(@("set"), @("unset"), @("set", "miss"), @("unset", "miss"))) {
    Add-Content $out "=== $($args_ -join ' ')"
    $log = [System.IO.Path]::GetTempFileName()
    $p = Start-Process -FilePath $py -ArgumentList (@("`"$PSScriptRoot\paddleocr_connectivity_spike.py`"") + $args_) -NoNewWindow -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    Get-Content $log, "$log.err" | Select-String "RESULT|FAILED|MODE|EVT|onnectivity|Checking connectivity|Model files already" | ForEach-Object { Add-Content $out $_.Line.Substring(0, [Math]::Min(250, $_.Line.Length)) }
    Remove-Item $log, "$log.err" -ErrorAction SilentlyContinue
}
