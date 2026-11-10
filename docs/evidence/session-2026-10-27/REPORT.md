# 2026-10-27 全 session 计入 + 睡眠循环 证据报告

- 目标（用户原话）：进行一次 engram 的 DSH 全 session 计入和睡眠循环。
- 硬约束：`~/.dsh/sessions` 只读取，不移动、不删除；不修改 DSH 安装与配置。
- 活库：`C:\Users\19259\.engram\engram.db`（engram 0.2.1，Python 3.10.6）
- 证据目录：`docs/evidence/session-2026-10-27/`

## 1. 结论摘要

| 项目 | 结果 |
| --- | --- |
| 扫描会话 | 96 个会话文件 / 5 个目录 / 63,954,758 B |
| 纳入计入 | 55 个主会话（41 个子代理按产品语义跳过） |
| 捕获结果 | created 1、unchanged 37、skipped:subagent 41、error 17（均为预期跳过，见 §3.2） |
| 会话被改动 | 0 个（95/96 文件 sha256 完全一致；唯一变化是当前活跃会话，DSH 自己写入） |
| 睡眠 run | `sleep_5f1bccab3f2446d9`，done，5m38s，budget 200 用掉 113 |
| 复核 | 4 条提案：accepted 1、rejected 3（3 条均因悬空 episode，见 §6.1） |
| 新增记忆 | insight_7f9a02e7db0b4864（draft，quote 逐字回源通过）+ 2 条 sleep_perception |
| 待人工裁决 | 1 条（prop_e7366b6be9404f94） |

## 2. 基线 → 现状

| 计数 | before | after | Δ |
| --- | --- | --- | --- |
| node | 60 | 64 | +4 |
| ├ experience | 49 | 50 | +1 |
| ├ insight | 1 | 2 | +1 |
| ├ sleep_perception | 4 | 6 | +2 |
| node_evidence | 121 | 123 | +2 |
| sleep_run | 2 | 3 | +1 |
| proposal | 6 | 10 | +4 |
| edge / access_log / sleep_pool / persona_version | 0 / 83 / 4 / 8 | 0 / 83 / 4 / 8 | 0 |
| episode 文件 | 116 | 117 | +1 |
| db 文件 | 655,360 B | 655,360 B | 0（增量在 WAL，未 checkpoint） |

基线由 `baseline.py` 生成（只读打开 db + 逐会话 sha256/bytes）：`before.json`、`after.json`。

## 3. 全 session 计入

### 3.1 口径

`adapters/dsh/index.js:386` 与 `engram capture` 文档一致：子代理会话是“工作”不是“记忆”，默认跳过；本次未使用 `--include-subagents`。

### 3.2 结果（`capture-all.out` / `capture-log.jsonl`）

```
sessions=96 subagents=41 captured=55
created=1 unchanged=37 skipped:subagent=41 error=17
```

- created：`session-a988f4cb-2100-4624-833e-8bb9b97c2f85`（即当前会话，72 条事件）
- error 17 属于产品应有的“不计入”：15 个只有会话头（提取不到任何事件），2 个没有文本 user 消息。

### 3.3 只读证明

对 96 个会话文件做 sha256 前后比对：95 个完全一致，文件数、路径集合、mtime 均未变（无移动、无删除、无重写）。唯一变化的是当前活跃会话 `session-a988f4cb…`（163,291 → 181,846 B），由 DSH 自身在对话过程中追加写入。

DSH 侧未触碰：`~/.dsh/AGENTS.md`（mtime 2026-10-25 08:59）、`~/.dsh/profiles/web/cordis.patch.yml`（2026-10-26 12:41）均早于本次运行（09:45 起）。

## 4. 睡眠循环

先 dry-run（`sleep-dryrun.json`）确认这次会做什么、且不落 `sleep_run` 行；再真跑（`sleep-run.json`）。

```
run=sleep_5f1bccab3f2446d9  01:49:35Z → 01:55:13Z  status=done  budget=200 remaining=87
decay        applied  50 候选 / 6（0 delete, 0 archive）
dedupe       proposal 2 扫描 / 0 重复
contradiction proposal 2 → 1 条提案
perception   applied  50 扫描 → 2 条新节点
emergence    proposal scanned 3 / insights 1 / proposals 1
review       reviewed 4, rejected 3 → accepted 1
skipped      session_card / lesson_extraction / lesson_validation / persona_evolution（各自 reason 落库）
```

预算按 `scanned` 计步（步长 `min(remaining, 50)`），因此 200 预算只消费到 113 就自然收尾。

### 4.1 本地 p3b 轨迹（`p3b/runs/p3b_f47c66f1f370.jsonl`）

| 阶段 | 结果 |
| --- | --- |
| tag | skipped（`tagging.enabled=false`） |
| summarize | 3 条成功：54305 字 → 443 tok @18.21 tok/s；70217 字 → 首次 1100 tok 截断、重试 306 tok @21.26；830891 字 → 390 tok @18.21（同样被 max_tokens 截断） |
| cooldown | 60.3s（51 °C，恢复阈值 55 °C） |
| reflect | 323 tok @4.29 tok/s；1 条 emergence 被丢（“fewer than 2 supporting summaries”）；generalization 被丢（“需要 ≥2 个可合并节点且 ≥2 条摘要支持”） |
| structure | 5 条 fact_dropped（“找不到可逐字回源的片段”）+ 1 次 `output_incomplete`（finish_reason=length）+ 1 条 fact_written |
| done | 3 条摘要 |

模型：Qwen3.5-4B（summarizer, ngl 99）+ gemma-4-12B（reflector, ngl 36），GTX 1060 Max-Q 6 GB。

### 4.2 本轮产物

`insight_7f9a02e7db0b4864`（draft / kind=preference / confidence 0.6 / source=p3b-fact / supported_by `experience_9972fd3da9ae41c4`）：

> pattern：用户希望 CU 插件具备查找 session 和在工作区内创建会话的自动化能力。

证据 `ep_ce028bfb2b18b2b5`，85 字逐字 quote 校验通过（`emergence-detail.txt` / `verify.txt`）：

> “我们的浏览器插件是不是应该不仅仅只是一个传输层，它也应该是我们 DSH 的第二界面，用来查找 session，并且按照当前页面在对应的工作区内创建会话，并且完成自动化呢？”

对应提案 `prop_e7366b6be9404f94` 由确定性复核 accepted，进入人工裁决队列。这同时验证了 2026-10-25 的 D5 修复（p3b-fact 单来源可过复核）在真实链路里生效。

## 5. 校验

- `engram dream`：待人工裁决 1；复核未通过 6（3 条本轮 + 3 条 2026-10-25），全部是 `episodes.exist: episode 不存在`。
- `engram doctor --host dsh`：host/state/mcp/hook 均 ok，inject 40 次（最近 2026-10-27T01:45:39Z）；两条既有 warn：AGENTS.md 安装后被改过、evidence 63 条悬空（§6.1）。
- 单元测试：`python -m unittest discover -s tests` → 590 个测试，4 个 error，全部来自未跟踪的 `tests/test_evidence_health.py`（见 §6.4），与本次运行无关（未改任何源码）。`tests-core.out`。

## 6. 发现（本轮只记录，未改代码、未改数据）

### 6.1 U2 比 2026-10-25 报告严重得多：63 条悬空证据

`doctor` 的 evidence 检查（`engram/install.py:1123 _dangling_evidence_check`）现在会直接报数：

```
[warn] evidence 63 条证据指向已不存在的 episode：ep_02848c9b27c35367、ep_05603c1aaa9f2142、ep_0993ec82618e0526 等 63 个
```

按节点创建日期归因（`dangling-analysis.txt`）：

- 2026-10-20 与 2026-10-21 创建的 **全部** 节点（10 个 experience + 4 个 claim + 1 个 lesson）共 63 条证据 **全部** 悬空；
- 2026-10-24 起创建的节点（含本轮）共 59 条证据 **全部** 可回源（0 悬空）。

即：episode 文件最早只到 2026-10-22，10-22 之前的 episode 在一次性清理/迁移中消失，但 `node_evidence` 行保留了下来。现在 `store.add_evidence` 会拒绝不存在的 episode（`engram/store.py:529`），所以新数据不会再产生悬空引用，历史债仍在。

后果（本轮可见）：perception 与 contradiction 作业每次都生成引用这些旧 episode 的提案，复核阶段 `episodes.exist` 永久失败 → 每次睡眠稳定产生 3 条“必被拒”的提案。10-25 与 10-27 两次 run 的提案内容完全相同，只是 id 不同。

建议（未执行，需产品决策）：给 `doctor evidence` 配套一个 `engram repair --drop-dangling-evidence`（或把悬空证据降级为 `unverified` 而不是删除），否则睡眠复核噪声会一直累积。

### 6.2 U4 摘要截断仍在

830,891 字的会话摘要 390 tok 就 `finish_reason=length`，70,217 字那条重试后才 306 tok 落地——摘要质量对超长会话仍偏“压缩过头”。

### 6.3 perception 每轮重复建节点

同一组 correction/tool_error 聚类，每次睡眠都新建 2 个同 observation 的 draft 节点（10-25 两个 + 10-27 两个），dedupe 作业扫 2 条、判 0 重复，没拦住。当前 6 条 sleep_perception 中至少 4 条是重复内容。

### 6.4 `tests/test_evidence_health.py` 是坏掉的 WIP

未跟踪文件（mtime 2026-10-25 12:29）要求 `doctor` 增加 evidence 检查（现已实现），但测试自己在 setUp 里用 `store.add_evidence` 造悬空证据，而该 API 现在会直接抛 `EngramError: episode 不存在`，于是 4 个测试全 error。修法：先写 episode 文件再删，或用 SQL 直插。

## 7. 如何复跑

```bash
cd /c/test/engram
python docs/evidence/session-2026-10-27/baseline.py docs/evidence/session-2026-10-27/before.json
python docs/evidence/session-2026-10-27/capture-all.py          # 只读枚举 + 逐会话 capture
python -m engram sleep run --budget 200 --json
python -m engram dream
python -m engram doctor --host dsh
```

## 8. 产物清单

| 文件 | 内容 |
| --- | --- |
| `baseline.py` / `capture-all.py` | 基线快照脚本 / 全 session 捕获脚本 |
| `before.json` / `after.json` | 运行前后的 DB 计数 + 96 个会话文件的 sha256/bytes |
| `capture-all.out` / `capture-log.jsonl` | 捕获汇总 / 逐会话结果 |
| `after-capture.json` | 捕获后计数 |
| `sleep-dryrun.json` / `sleep-run.json` | 预演 / 真实睡眠的 jobs |
| `emergence-detail.txt` | 新 insight 的 body + 证据 quote |
| `verify.txt` | 证据逐字校验、悬空统计、提案队列、sleep_run 行 |
| `dangling-analysis.txt` | 悬空证据按节点创建日期归因 |
| `tests-core.out` | 单元测试输出（590 tests） |
| `demo-lost-recall.py` / `lost-recall.out` | 活库只读演示：丢失来源的卡片带 `(lost)` 且 `evidence_provenance.weight=1.5` |
| `demo-sleep-copy.py` / `sleep-copy.out` | 在活库副本上跑一次真实规则睡眠：引用丢失 episode 的 3 条提案全部 accepted |

## 9. 追加（2026-10-27 10:00 后）：丢失来源改为「加权」而不是「无效」

§6.1 的结论是“悬空证据导致提案被永久拒绝”。用户否决了清理方案（m00201）：

> 不要清理，这些节点证据增加权重，他们是真实存在过的，但是因为意外相关 session 丢失了，所以才证据悬空。

据此把语义从「证据无效」改为「证据更强」：

- 新模块 `engram/provenance.py`：`live` 1.0 / `lost` 1.5 / `unknown` 0.0。状态每次按文件系统推导（无 schema 迁移，备份恢复后自动回到 `live`）；`unknown` 只表示 id 本身非法，不是“丢失的历史”。
- 复核 `engram/sleep.py review_proposal`：规则 `episodes.exist` → `episodes.provenance`，只对非法 id 判失败；`lost` 行计入 `reviewer.evidence`（live/lost/unknown/weight/lost_sources/lost_sample），`quote.literal` 只校验 live 行。复核通过只代表进人工队列，不自动晋升。
- 召回 `engram/recall.py`：卡片 `src=` 标 `ep_…(lost)`，cards / explain items 新增 `evidence_provenance`、`evidence_lost`；**排序不变**（分数仍是 lexical 0.75 + recency 0.25）——为每个候选预取证据会破坏 `_attach_evidence` 的单次查询契约，且会话丢失不代表记忆更不该被召回。
- `engram/install.py _dangling_evidence_check`：文案改为「按丢失来源计入：权重 1.5，不参与逐字回源，也不会被复核拒绝」。
- 未删除任何 `node_evidence` 行，也未改 episode 文件。

验证（全部通过）：

- `python -m unittest discover -s tests` → **597 tests OK**（原 590 + 新增 7：`tests/test_provenance.py` 4 条、`tests/test_recall.py` 2 条、`tests/test_sleep.py` 1 条）；原 4 个 error 的 `tests/test_evidence_health.py` 同时修好（改成写真实 episode 再删文件）。
- 活库只读召回「DSH 插件配置」：两条 claim 卡都是 `src=ep_975965c5ff20d1ff(lost)`，`evidence_provenance={live:0,lost:1,unknown:0,weight:1.5}`（`lost-recall.out`）。
- 活库副本上跑真实规则睡眠（`sleep_6bf4ef4217f643ea`，`--no-emergence`）：同一批过去必被拒的提案现在 `accepted`——contradiction（lost 2 行 / weight 3.0）、perception（lost 56 行 / weight 129.0）、perception（lost 58 行 / weight 87.0），`problems=[]`（`sleep-copy.out`）。活库未被写入。
- `engram doctor --host dsh`：evidence 一条仍为 `warn`（63 个丢失来源，属预期），文案为「按丢失来源计入…」。

