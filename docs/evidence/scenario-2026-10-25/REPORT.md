# Engram 全场景尝试 · 2026-10-25

用户原话（m00001）：「对engram做一次全场景尝试，现在开始进行筛选和睡眠时间，按原先的md指示完成，缺插件注入等也要修复后在继续进行睡眠测试」。

本文件是本轮尝试的**唯一结论页**：哪些场景跑通了、哪些缺陷被修掉、哪些仍是债。所有数字都能在
`docs/evidence/scenario-2026-10-25/` 下的证据文件里重新算出来。

---

## 0. 一句话结论

插件注入、全量捕获、筛选、睡眠（含 12B 涌现）、提案复核、发布回写、CLI 生命周期、桌面七页全部真实跑通；
过程中修掉 **4 个真实缺陷**（1 个捕获崩溃、1 个 dry-run 会污染库、2 个让睡眠静默丢结果）。
睡眠的「洞见」链路虽然通了，但**每一条涌现都因规则要求 ≥2 个不同来源而被机械复核拒掉**——这是下一个要动的地方。

---

## 1. 环境与起点

| 项 | 值 |
| --- | --- |
| 仓库 | `C:\test\engram`，master，HEAD `6ddb2d3`，工作树另有 WP1/WP2/V2.3 未提交改动 |
| Python / .NET / DSH | 3.10.6 / 10.0.302 / `0.2.1-rc.2` |
| GPU | GTX 1060 Max-Q 6144 MiB（睡眠开工前占用 227 MiB） |
| 活库 `~/.engram` | 起点 node 19 / edge 0 / episode 1 / proposal 3 / sleep_run 1 / access_log 33 |
| 会话素材 | `~/.dsh/sessions` 78 个 `session.v4.jsonl.zstd` |
| 基线测试 | core 580 OK · p3b 76 OK · 桌面 70/70 |

> WAL 提醒：库文件本身只有 19 个节点，其余提交在 `engram.db-wal`（`engram serve` 的只读连接一直握着，未 checkpoint）。
> 朴素复制 `engram.db` 会少 36 个节点；本轮快照一律走 `sqlite3.Connection.backup()`（见 §4.4）。

---

## 2. 场景结果总表

| # | 场景 | 结果 | 证据 |
| --- | --- | --- | --- |
| S1 | 插件注入（`~/.dsh/AGENTS.md` 协议块 + `cordis.patch.yml` + hook junction） | ✅ 生效，`doctor` inject 项从 `warn` 变 `ok` | `install-apply.txt`、`doctor-after-install.txt`、`dump-config.txt` |
| S2 | MCP 子进程握手（recall/remember/explain/persona/status） | ✅ 五工具全部握手 | `doctor-deep.txt` |
| S3 | 人格发布回写（preview → apply → verify） | ✅ v8 `b9e31d9470f879c3`，两处受管块并存，DSH 热重载 | `publish-plan.json`、`publish-apply.json`、`publish-verify.json` |
| S4 | 全量捕获（78 个 DSH 会话） | ✅ 44 个 episode，node 19→52 | `capture-log.jsonl`、`after.json`、`sessions-unchanged.json` |
| S5 | 捕获不写会话文件 | ✅ 78 个文件只有「正在被宿主写的当前会话」在长 | `sessions-unchanged.json`（620141→826657 B，同 id 持续增长） |
| S6 | 筛选（type/status/host/project/q + 分页 + 深链 + facets） | ✅ 18/18 检查 | `filter-probe.json`、`screenshots/desktop-memory.png` |
| S7 | 睡眠（真实库一次 + scratch 快照一次完整 GPU 跑） | ⚠️ 跑通但涌现提案被规则拒 | `sleep-run-real.json`、`sleep-run-scratch.json`、`p3b-log-digest.txt` |
| S8 | 提案复核 → 人工裁决 | ⚠️ 复核跑通（4 条全 rejected）；裁决因无 accepted 提案**未能真跑**，只验了守卫 | `p5/proposal-approve-guard.txt`、`_scratch-proposals.txt` |
| S9 | CLI 全命令 sweep + 节点/证据/遗忘生命周期 | ✅ 33 步，真实链路 0 失败 | `p5/p5-summary.json`、`p5/p5b-summary.json` |
| S10 | serve 只读端面 | ✅ 12 个 GET 200，`/api/install` 405（只 POST），未知 episode 400（见 U9） | `serve-sweep.txt` |
| S11 | 桌面七页渲染 | ✅ 70/70 headless + 5 张真实窗口截图 | `screenshots/` |
| S12 | 全量测试 | ✅ core 584 · p3b 77 · 桌面 70/70 | `tests-core.out`、`tests-p3b.out`、`tests-desktop.out` |

---

## 3. 本轮修掉的缺陷

| id | 症状 | 根因 | 修法 | 回归 |
| --- | --- | --- | --- | --- |
| **D1** | 捕获 78 个会话里有 1 个直接崩：`UnboundLocalError: local variable 'truncated' referenced before assignment`（session-3022） | `engram/capture.py` `parse_events` 里 `truncated` 只在走 `_cap()` 的分支中赋值；当第一条可捕获记录是 `turn/end`（无文本）时被引用 | 每个事件先 `truncated = False` | `tests/test_capture.py::test_turn_end_as_first_record_keeps_truncation_state_bound` |
| **D2** | `sleep run --dry-run` 在库里留下一行 `status=paused` 的 sleep_run，之后 `sleep run --run <id>` 能把「预览」变成真改动 | `run_sleep` 的 insert/update 没按 `dry_run` 分支 | 三处写库全部 `if not dry_run:` | `tests/test_sleep.py` 既有 dry-run 用例 |
| **D3** | 真实睡眠跑完报 `insights=0`、不建 emergence 提案，但库里有 `insight_...` 节点 | `p3b/worker.py` 的 `RunLog.state()` 只认 `insight_written`，而 structure 阶段写的是 `fact_written`（worker.py:633 vs 673）→ `parsed["insights"]` 为空 | `state()` 同时认两个事件名 | `p3b/test_worker.py::test_structure_facts_also_count_as_written_insights`；现场回放 `p3b_5f350b858063` 的 insights 由 `[]` 变 `[insight_a43687e0899d475c]` |
| **D4** | 3 条可总结会话里有 2 条整条丢失（`finish_reason=length`、`output_incomplete`） | `p3b/worker.py:382` `max_tokens=400`，真实会话摘要写不完 | 提到 900（仍塞得进 4096 ctx + 8000 字转写） | `p3b` 77 tests；scratch 跑里 602 token 的成功、900 那条仍截断（见 U4） |
| **D5** | 夜间涌现提案**永远**被复核拒绝：`emergence.support` 要 ≥2 个不同来源，而 structure 阶段每条 insight 只挂 1 个 experience（见 U1） | 规则不区分「跨会话抽象」（reflect）与「单会话事实」（structure，body 带 `source: p3b-fact`） | `review_proposal` 按节点 body 的 provenance 分档：`p3b-fact` 要 ≥1 个来源，其余仍要 ≥2；payload 自报 `source` 不生效 | `tests/test_sleep.py` 4 条（单来源无 provenance 拒 / 单会话事实 1 来源收 / 0 来源拒 / payload 不能自报）；`u1-verify.txt` 在活库快照上 A 收 B 拒 C 拒 |

> 另有两个**跑批工具**问题（不是产品缺陷）：`capture-all.py` 用 `text=True` 按 GBK 解码 CLI 的 UTF-8 输出导致 reader 线程崩；`--json` 是 `indent=2` 的**多行**输出，不能按行 parse。

---

## 4. 各场景细节

### 4.1 注入（用户点名的「缺插件注入」）

`engram install --host dsh` 写了三处，DSH 读配置即可生效（无需重启）：

1. `C:\Users\19259\.dsh\AGENTS.md` — 新建，含 `BEGIN/END ENGRAM PROTOCOL: dsh` 受管块；
2. `C:\Users\19259\.dsh\profiles\web\engram-hook` — junction 指向仓库 `adapters\dsh`（不复制）；
3. `C:\Users\19259\.dsh\profiles\web\cordis.patch.yml` — 受管块 `mcp-engram`（`@deepseek-ai/dsh-mcp-client` stdio）+ `engram-hook`。

验证链（全部有落盘文件）：

- `dsh --profile web --dump-config` 里出现 `id: mcp-engram`、`id: engram-hook`、`name: file:///C:/Users/19259/.dsh/profiles/web/engram-hook/index.js`；
- `engram doctor --host dsh`：`state 3 个受管文件 ok` / `md ok` / `mcp ok` / `hook ok`，`inject` 由安装前的 `[warn] 27 次 cli recall` 变成 `[ok] hook 注入 1 次`；
- `engram doctor --host dsh --deep`：真起 MCP 子进程并握手 5 个工具；
- 活体证据：本会话系统提示里出现 `【Engram 记忆】`（persona `dsh v8 b9e31d9470f879c3`）与 `ENGRAM PROTOCOL: dsh` 受管块，`access_log` 对应行 `source=hook`。

`node --test adapters/dsh/test` 在本机是**目录名当文件**的坏用法（报 `test at adapters\dsh\test:1:1 ✖`），正确入口是 `node --test adapters/dsh/test/hook.test.mjs` → 17 tests / 0 fail。

### 4.2 捕获

- 首轮 78 个会话：29 新建、29 子代理跳过、3 未变、1 更新、16 报错（13 条「只有会话头」、2 条「没有文本 user 消息」属预期；1 条是 D1）。
- 修 D1 后重跑：29 未变、5 更新（活跃会话又长了）、29 子代理跳过、15 预期报错；session-3022 抓到 106 个事件、`ep_0f4357b4e2f99b0c`。
- 不写会话文件的证明：78 个 `session-*.jsonl.zstd` 的 sha256，唯一变化的 `session-13c9d0c6…` 字节数从 620141 涨到 826657（继续写），是同一条会话在长，不是被改写。

### 4.3 筛选

`filter-probe.py` 对只读 serve（8766）做 18 项断言，**18/18 通过**，其中：

- facets 的 `types/statuses/hosts` 与 DB 逐项相等（下拉框不会撒谎）；
- 无筛选 55 条 = DB 55 条；`type=experience` 44；`type=experience&status=draft` 与 DB 一致；`host=dsh` 55；
- 分页 7 条一页走 8 页，55 行无重复、无遗漏、`has_more` 诚实；
- 搜索是 FTS 投影（`node_text`：type + 标题/意图/动作/证据等字段，**不是**原始 JSON body），按同一投影算真值：`engram` 8 条 30.8 ms、`筛` 1 条 16.1 ms、`人格` 1 条 5.5 ms；
- `type=entity` 返回空（不会退化成全量）、未知节点 404、**不在当前筛选窗口的节点仍可深链打开**；
- 提案按 `denied/approved/pending_review` 三种状态筛，数量与 DB 一致。

桌面侧见图 `desktop-memory.png`（类型/状态/宿主三个下拉 + 搜索框 + 分页），`desktop-recall.png`（注入文本预览）。

### 4.4 睡眠

**真实库**（默认 home，`--budget 200`）：`sleep_4c9e204760394b23`，00:48:45Z→00:51:26Z，done。
结论 `insights=0/changed=0` → 触发 D3 排查；p3b 轨迹里其实写过一个 insight（`fact_written`）。

**scratch 快照**（不动活库，`sqlite3.Connection.backup()` 拉出 55 节点 + 44 episode）：`sleep_fc30f0e2eb8842e9`，
00:59:02Z→01:05:24Z（6 分 22 秒 GPU），budget 200 余 98，jobs：

| job | 结果 |
| --- | --- |
| decay | scanned 50 → changed 0；scanned 2 → changed 0 |
| dedupe | scanned 2，0 组重复，0 提案 |
| contradiction | scanned 2，1 个桶，**1 提案** |
| perception | scanned 44，**changed 2** |
| **emergence** | scanned 2，**insights 1，proposals 1**（D3 修复在真实链路上生效） |
| session_card / lesson_extraction / lesson_validation / persona_evolution | skipped，理由落盘（不重复建卡 / 本阶段无本地模型 / 缺 n_use·n_success 写入方 / 需 ≥3 感知 + ≥2 轮） |

p3b 轨迹 `p3b/runs/p3b_82611f72c348.jsonl`（摘要见 `p3b-log-digest.txt`）：

- summarize：2 条成功（`experience_d9487dc80ac0425b` 602 tok @20.42 tok/s、`experience_9972fd3da9ae41c4` 397 tok @18.62 tok/s）；`experience_be27da1196e54f68`（70217 字）仍在 900 处 `finish_reason=length` 被丢；`experience_c4f1e0c46c644e10` 无 episode 文本跳过；
- cooldown → reflect（gemma-4-12B-it ngl36，345 tok @**2.56 tok/s**）→ ground（85 tok @7.68）→ structure；
- structure 4 条事实：3 条 `fact_dropped`（「找不到可逐字回源的片段」），1 条 `fact_written` → `insight_92e8287a134f4169`。

复核：4 条全部 rejected，原因逐条落盘：

- 3 条（1 contradiction + 2 perception）：`episodes.exist` 失败——引用的 `ep_975965c5ff20d1ff`、`ep_9d28242a009f4d4c` 等**在活库和快照里都不存在**（历史悬空引用，见 U2）；
- 1 条 emergence：`emergence.support: 涌现必须由 ≥2 个不同来源支持，实际 1`（见 U1，已由 D5 修复）。

桌面侧见图 `screenshots/desktop-sleep-before.png` 与 `desktop-sleep-after.png`（后者是真实库跑完后的「昨日」卡片：1 条矛盾 / 2 条感知 / 1 个矛盾未解决，3 项已应用 · 2 项转提案 · 4 项跳过）。

### 4.5 其余

- **CLI sweep**（scratch）：`status/hosts/doctor/flow validate/sleep list/sleep show/dream/find/recall/anchor/proposal list` 全 0 退出；
- **守卫**（应当失败，全部正确拒绝）：`lesson` 直接建 `proposed` → 「需要证据」；证据 quote 不是原文子串 → 拒绝；无证据晋升 `proposed` → 拒绝；对 `rejected` 提案 `proposal approve` → 「只有 accepted 的提案能进人工裁决」；
- **证据链**：新建 lesson（draft）→ `evidence add`（用 `ep_00cf31c74d0beea5` 的逐字原文）→ `node status proposed` → `explain`/`find` 都看得到 → `forget` 软删变 `expired` → `--purge` 后 `node show` 报「节点不存在」；
- **发布回写**：`publish plan`（before `c219bb457997019d` → block `1fab65505e86fc28`，v8）→ `apply`（留 `.engram-backup-c219bb457997019d`）→ `verify`（`in_sync true`、`bytes 2486`、`hash b9e31d9470f879c3`）。归档的 `publish-*.json` 是**发布已生效后**再跑一次的幂等结果：`plan.changed=false`、`apply.status=unchanged`、`verify.in_sync=true`（`block_hash` 在两个命令里算法不同：plan/apply 是 `1fab65505e86fc28`，verify 是受管块整体 `f577e864d457038c`，内容哈希均为 `b9e31d9470f879c3`）；
- **serve 端面**：`health/core/overview/facets/nodes/sleep/dream/flow/hosts/persona/pool/proposals` 12 个 GET 全 200；
- **测试**：core **584 OK**、p3b **77 OK**、桌面 **70/70**（headless 真窗口）。
- **U1 复验**（`verify-u1.py` → `u1-verify.txt`）：在活库快照 `verify-home/` 上按 `job_emergence` 的 payload 建真提案再复核——A 单会话事实（`source=p3b-fact`，1 个来源）→ **accepted**；B 抹掉 body 的 `source` → **rejected**（「实际 1 < 2」）；C 节点无 `source` 但 payload 自报 `p3b-fact` → **rejected**。三项全符预期。

---

## 5. 未解决（按优先级）

- **U1 已修复（D5）——涌现支持数按 provenance 分档**：`emergence.support` 不再一律要 ≥2 个来源。节点 body 带 `source: p3b-fact`（structure 阶段对单会话写的事实）时只需要 **1 个来源**，因为它的主张只覆盖那一场会话、且带可逐字回源的 quote；reflect 写出的跨会话抽象仍要 **≥2 个不同来源**。provenance **只从节点 body 读**，提案 payload 里自报 `p3b-fact` 无效（防止调用方给自己降门槛）。回归用例 4 条，`u1-verify.txt` 在活库快照上验了「接受 / 抹掉 provenance 后拒绝 / payload 自报仍拒」三向。**仍未做的产品级改进**：worker 侧把同一条洞见合并多条 summary 后再做 `supported_by`——那是让 reflect 抽象真能过门的正路，不是本轮的规则修补。
- **U2 悬空 episode 引用**：`node_evidence` 里有指向已不存在 episode 的行（本轮 4 个 id），任何引用它们的 contradiction/perception 提案每次跑都被拒，形成永久噪音。建议 `engram doctor` 增加 dangling-evidence 检查，并提供一次性清理/标记命令。
- **U3 WAL 快照**：`backup/engram.db.bak`（397312 B）只有 19 个节点，**不是完整回滚点**（保留原样以留痕）。正确快照见 `snapshot-db.py`。
- **U4 超长会话摘要**：70217 字的 `experience_be27da1196e54f68` 在 900 token 处仍截断。要么按字数自适应预算（同时缩转录窗口），要么在 summarize 前做转写裁剪；不要单纯加 max_tokens（4096 ctx 会爆）。
- **U5 人工裁决路径未真跑**：本轮没有任何提案通过机械复核，`proposal approve/deny` 只验到守卫。D5 修复后 emergent 提案已能进 `accepted`（`u1-verify.txt` 的 A 局面），下一次真实夜间跑即可补上 approve→approved 的闭环，本轮仍未跑。
- **U6 活库孤儿 insight**：`insight_a43687e0899d475c` 是 D3 修复前那次跑写下的节点，没有对应提案——`job_emergence` 只给**本轮 worker 写回**的 insight 建提案，历史残留不会被回填。保留节点不动，它现在正好是 D5 的验证样本（`u1-verify.txt` A 局面 accepted）。
- **U7 既有债**：`--flow` 不驱动 sleep 执行顺序；真实库 0 条边；recall 不按 project 过滤；apphost 仍进不到托管 Main（截图一律走 `tools/run-app.cmd` / `-UseDotnet`）。
- **U8 错误码不一致（低）**：`GET /api/node/<missing>` 是 404 `not_found`，`GET /api/episode/<格式合法但不存在>` 却是 **400** `engram_error`（见 `serve-sweep.txt`）。建议 `ep_episode` 改抛 `HttpProblem(404, ..., "not_found")`；本轮未改（属接口契约，需连带调 `tests/test_serve.py`）。

---

## 6. 复现

```powershell
# 注入 + 校验
python -m engram install --host dsh --yes
dsh --profile web --dump-config | Select-String "id: mcp-engram|id: engram-hook"
python -m engram doctor --host dsh --deep

# 筛选（先起只读 serve）
python -m engram serve --port 8766 --read-only --no-open
$env:PYTHONPATH='C:\test\engram'; python docs\evidence\scenario-2026-10-25\filter-probe.py

# 睡眠（scratch 快照，不碰活库）
python docs\evidence\scenario-2026-10-25\snapshot-db.py
$env:ENGRAM_HOME='C:\test\engram\docs\evidence\scenario-2026-10-25\scratch-home'
python -m engram sleep run --budget 200 --json
python docs\evidence\scenario-2026-10-25\digest-p3b.py p3b\runs\<run>.jsonl

# CLI 生命周期
pwsh -NoProfile -File docs\evidence\scenario-2026-10-25\p5-sweep.ps1
pwsh -NoProfile -File docs\evidence\scenario-2026-10-25\p5b-evidence.ps1
```

---

## 7. 证据索引

| 文件 | 内容 |
| --- | --- |
| `before.json` / `after.json` | DB/节点/episode/会话哈希快照 |
| `baseline-git.txt` | 开跑时工作树状态 |
| `install-dryrun.txt` / `install.log` / `doctor-before.txt` / `doctor-after-install.txt` / `doctor-after-inject.txt` / `doctor-deep.txt` / `dump-config.txt` | 注入修复全过程 |
| `publish-plan.json` / `publish-apply.json` / `publish-verify.json` | 人格发布闭环 |
| `capture-all.py` / `capture-log.jsonl` / `capture-all-rerun.out` | 78 会话捕获与重跑 |
| `sessions-unchanged.json` | 会话文件零写入的证明 |
| `filter-probe.py` / `filter-probe.json` | 18 项筛选断言 |
| `snapshot-db.py` | WAL 安全的库快照 |
| `sleep-run-real.json` / `sleep-run-scratch.json` / `p3b-log-digest.txt` | 两次睡眠跑与 12B 轨迹摘要 |
| `_scratch-proposals.txt` | 10 条提案的逐条复核结论 |
| `p5/`、`p5-sweep.ps1`、`p5b-evidence.ps1` | CLI sweep 与生命周期逐命令输出 |
| `serve-sweep.txt` | serve 端面扫描 |
| `tests-core.out` / `tests-p3b.out` / `tests-desktop.out` | 三套测试的完整输出 |
| `screenshots/` | 5 张真实窗口截图（概览/记忆/召回/睡眠 before/睡眠 after） |

