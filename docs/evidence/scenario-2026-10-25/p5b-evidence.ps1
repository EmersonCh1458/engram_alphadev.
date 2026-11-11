# P5b: the evidence-backed lifecycle (add -> evidence -> proposed -> explain -> purge).
$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"
$env:ENGRAM_HOME = (Resolve-Path "docs\evidence\scenario-2026-10-25\scratch-home").Path
$out = "docs\evidence\scenario-2026-10-25\p5"
$episode = "ep_00cf31c74d0beea5"
$quote = Get-Content (Join-Path $out "quote.txt") -Raw
$quote = $quote.Trim()
$log = @()

function Run($name, [string[]]$argv) {
  $stdout = & python -m engram @argv 2>&1 | Out-String
  $code = $LASTEXITCODE
  Set-Content -Path (Join-Path $out "$name.txt") -Value $stdout -Encoding utf8
  $head = (($stdout -split "`n" | Where-Object { $_.Trim() } | Select-Object -First 1) -replace "`r", "")
  if ($head.Length -gt 110) { $head = $head.Substring(0, 110) }
  $script:log += [pscustomobject]@{ step = $name; exit = $code; head = $head }
  Write-Output ("[{0}] {1} -> {2}" -f $code, $name, $head)
  return $stdout
}

$body = @{
  when      = "当会话里出现插件注入配置时"
  do        = "先看 doctor 的 inject 项，再看 access_log 的 source=hook 行"
  because   = "注入是否生效只能由记账行证明，不能由配置里有那一行证明"
} | ConvertTo-Json -Compress
Set-Content -Path (Join-Path $out "lesson2.json") -Value $body -Encoding utf8

$added = Run "b-node-add" @("node", "add", "--type", "lesson", "--input", (Join-Path $out "lesson2.json"), "--host", "dsh", "--project", "scenario")
$nodeId = (($added -split "`n" | Where-Object { $_.Trim() } | Select-Object -Last 1) -replace "`r", "").Trim()
Write-Output "node: $nodeId"
Run "b-node-show" @("node", "show", $nodeId)
Run "b-evidence-add" @("evidence", "add", $nodeId, $episode, "--quote", $quote)
Run "b-evidence-list" @("evidence", "list", $nodeId)
Run "b-node-status" @("node", "status", $nodeId, "proposed", "--reason", "证据链已验证")
Run "b-node-show-proposed" @("node", "show", $nodeId)
Run "b-explain" @("explain", $nodeId)
Run "b-find" @("find", "注入是否生效", "--limit", "5")

# Tidy the scratch copy: purge every lesson left behind by earlier sweep runs.
$leftovers = @("lesson_150b1b6aa0634966", $nodeId) | Select-Object -Unique
foreach ($id in $leftovers) {
  Run "b-purge-$id" @("forget", $id, "--purge", "--yes", "--reason", "scenario sweep cleanup")
}

$log | ConvertTo-Json -Depth 3 | Set-Content -Path (Join-Path $out "p5b-summary.json") -Encoding utf8
$failed = @($log | Where-Object { $_.exit -ne 0 })
Write-Output ("steps={0} failed={1}" -f $log.Count, $failed.Count)
