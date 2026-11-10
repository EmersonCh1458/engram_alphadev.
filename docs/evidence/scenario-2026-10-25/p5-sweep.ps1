# P5 CLI sweep against the scratch snapshot (never the live home).
$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"
$env:ENGRAM_HOME = (Resolve-Path "docs\evidence\scenario-2026-10-25\scratch-home").Path
$out = "docs\evidence\scenario-2026-10-25\p5"
New-Item -ItemType Directory -Force -Path $out | Out-Null
$log = @()
$episode = (Get-ChildItem -Recurse -File "$env:ENGRAM_HOME\episodes" | Select-Object -First 1).BaseName

function Run($name, [string[]]$argv) {
  $file = Join-Path $out "$name.txt"
  $stdout = & python -m engram @argv 2>&1 | Out-String
  $code = $LASTEXITCODE
  Set-Content -Path $file -Value $stdout -Encoding utf8
  $first = ($stdout -split "`n" | Where-Object { $_.Trim() } | Select-Object -First 1)
  if ($first.Length -gt 120) { $first = $first.Substring(0, 120) }
  $script:log += [pscustomobject]@{ step = $name; exit = $code; head = $first }
  Write-Output ("[{0}] {1} -> {2}" -f $code, $name, $first)
  return $stdout
}

Set-Content -Path (Join-Path $out "env.txt") -Value ("ENGRAM_HOME=$env:ENGRAM_HOME`nepisode=$episode") -Encoding utf8

Run "status" @("status")
Run "hosts" @("hosts")
Run "doctor-dsh" @("doctor", "--host", "dsh")
Run "flow-validate" @("flow", "validate")
Run "sleep-list" @("sleep", "list", "--limit", "5")
Run "sleep-show" @("sleep", "show", "sleep_fc30f0e2eb8842e9")
Run "dream" @("dream")
Run "find-睡眠" @("find", "睡眠", "--limit", "5")
Run "recall-scenario" @("recall", "全场景 筛选 睡眠 注入", "--limit", "3", "--budget", "1200", "--source", "cli")
Run "anchor" @("anchor", "--host", "dsh")
Run "proposal-list" @("proposal", "list")
Run "proposal-approve-guard" @("proposal", "approve", "prop_30fecd6eed7d4870")

# Node lifecycle on the scratch copy: add -> show -> evidence -> find -> forget -> purge.
$body = @{ when = "当需要验证 P5 节点生命周期时"; do = "在 scratch 快照里新建一条 lesson 并走完整状态链"; because = "全场景尝试需要证明 CLI 写路径不只在测试里可跑" } |
  ConvertTo-Json -Compress
Set-Content -Path (Join-Path $out "lesson.json") -Value $body -Encoding utf8
$added = Run "node-add" @("node", "add", "--type", "lesson", "--input", (Join-Path $out "lesson.json"), "--host", "dsh", "--project", "scenario")
$nodeId = ($added -split "`n" | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim()
Write-Output "added node: $nodeId"
Run "node-show" @("node", "show", $nodeId)
Run "evidence-add" @("evidence", "add", $nodeId, $episode, "--quote", "全场景尝试")
Run "evidence-list" @("evidence", "list", $nodeId)
Run "node-status-proposed" @("node", "status", $nodeId, "proposed", "--reason", "scenario sweep")
Run "find-场景" @("find", "场景", "--limit", "5")
Run "explain-node" @("explain", $nodeId)
Run "forget-soft" @("forget", $nodeId, "--reason", "scenario sweep cleanup")
Run "node-show-forgotten" @("node", "show", $nodeId)
Run "forget-purge" @("forget", $nodeId, "--purge", "--yes", "--reason", "scenario sweep purge")
Run "node-show-purged" @("node", "show", $nodeId)

$summary = @{ generated_at = (Get-Date).ToString("s"); home = $env:ENGRAM_HOME; steps = $script:log }
$summary | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $out "p5-summary.json") -Encoding utf8
$failed = @($script:log | Where-Object { $_.exit -ne 0 })
Write-Output ("steps={0} failed={1}" -f $script:log.Count, $failed.Count)
$failed | ForEach-Object { Write-Output ("  FAILED {0}: {1}" -f $_.step, $_.head) }


