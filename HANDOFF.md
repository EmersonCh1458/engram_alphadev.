# Engram 任务交接（从卡死会话迁出）

> **2026-11-11：当前进行的是 V3.0「有人味」前端重构，不是本文档记载的 P0–P4c 阶段。**
> 接手请先读 [`docs/handoff-v3-ui.md`](docs/handoff-v3-ui.md)（分支 `refactor/v2.4-ui`、
> P0–P3 已完成、P4–P7 未开始、验证命令、踩坑清单、已知遗留）。
> 下面是从 2026-10-19 起的**历史日志**，按日期追加，只用于查「某个机制为什么这么设计」。

## 当前测试基线（2026-10-22 复核）

- `python -m unittest discover -s tests` → **529 OK**（2026-10-22 M0–M2 后实测；基线 475，新增 54 条）。
- `node --test adapters/dsh/test/hook.test.mjs` → **17/17 pass**（基线 15/15）。
- `tools/test-app.ps1`（headless）→ **58/58 pass**（基线 46；M0-01 修竞态、M2-10 新增 4 条）。

> 下面的「进度日志」按日期追加，各轮「验证」里的数字是**当轮的历史快照**（421/425/427、9/9、
> 31-31、36/36 等），不代表当前状态；当前口径以本节与 `docs/audit/2026-10-22-full-audit.md` 为准。

## 桌面 V2.0（2026-10-21）

已实现并验证 Nocturne 小 N 版本：总览 Today（待裁决 + 最近编年 + 昨夜 Night Report）、
记忆虚拟化 Spine + Trace Map、睡眠 Night Report + 统一操作条、居中设置、安静占位页；
窗口 placement / 960×560 / 1096×720；19 条 headless 测试 + P0 批量范围证明。
真实库仍是 0 边，全屏图不实现；V2.1 再做状态/遗忘、人格、接入、SSE 与边生成。
设计契约见 `DESIGN.md`，ADR 见 `docs/adr/0002-desktop-v2-nocturne.md`。

## 为什么要换会话

原会话 `Agent 持久记忆与人格化机制设计` 的上下文已经涨到 **~247K / 200K 窗口**，超窗 47K。

它每次想继续工作，都必须先压缩上下文；而 DSH 的压缩摘要**用的是该会话「最后一次真实请求」的路由**：

```
target = 配置的 summarizationProvider/Model
      ?? 最后一次 requestHeader 的 route      ← 实际走的是这里
      ?? AgentOptions 的 provider/model
```

该会话最后一次真实请求是 `qoder/DeepSeek-Flash`（20:15:57）。而 qoder 国际版网关此刻在排队限流，
所以每次压缩都在同一个地方失败：

```
503: {"message":"Qoder is busy — the request was queued (retry in ~30s)","type":"rate_limit"}
```

UI 里切模型**改不了这条路**：`model/selection` 只影响「下一次请求」，而请求永远排在压缩之后 →
压缩失败 → 没有下一次请求 → 路由永远停在 qoder。**死锁。**

`/compact` 20:41:10 发起、20:43:36 同样吃这个 503，界面显示
「Compaction could not produce a useful summary」。

## 现在在哪

```
C:\test\engram\
├── PLAN-Engram-v5.md      ← 完整计划（从旧会话抢救出来的原文，6889 字符）
├── pyproject.toml
├── .gitignore
└── engram\
    ├── __init__.py
    └── model.py
```

进度：刚建完骨架，Python 3.10.6 + FTS5 可用（原计划写 3.12，已按本机降到 ≥3.10）。

## 新会话第一句这样发

> 读 C:\test\engram\PLAN-Engram-v5.md 和 C:\test\engram 下已有代码，按计划继续实现。
> 上下文到 70% 时提醒我开新会话，并把进度写回 HANDOFF.md。

## 下次别再踩的坑

- 不要在一个会话里把上下文堆到 200K；到 70~80% 主动换会话
- 压缩进行中**不要切模型**，那会直接取消压缩（本次白等了 3 次共 6 分钟）
- 压缩摘要跟着「最后一次真实请求」的路由走，所以**别让某个已故障的 provider 成为最后一次请求**
- 22:00–08:00 是 Qoder 错峰窗口，国际版排队会缓解

---

## 进度日志（新会话，只追加）

### 2026-10-19 · S0 契约冻结（完成）

- `engram/model.py`：扩展 `STATUSES`（补 proposed/experimental/validated/current），新增按类型白名单
  `STATUS_BY_TYPE`、表驱动必填校验 `NODE_FIELD_RULES`/`NODE_ENUM_FIELDS`、边关系白名单
  `EDGE_RELATIONS`、`requires_evidence`（persona/persona_overlay 豁免）、`validate_host`。
  旧 API（EngramError / new_id / canonical_json / content_hash / validate_persona_body /
  validate_overlay / node_title / node_text）保持不变。
- 新增 `engram/config.py`：`EngramPaths`、`resolve_paths`（ENGRAM_HOME，惰性不建目录）、
  `detect_host`（只认环境变量）、`detect_project`、原子写 `save_config/load_config`。
- 新增 `engram/db.py`：`connect`（WAL/foreign_keys/busy_timeout）、`ensure_schema`
  （只建 node/edge/node_evidence/persona_version/access_log/node_fts，`PRAGMA user_version`）。
  sleep_run/proposal/publication/policy 按计划推迟到 P3/P4。
- 新增 `tests/test_model.py`（19 条，含零网络 import 扫描），`python -m unittest tests.test_model` 全绿。

下一步：S1 = `episode.py` + `store.py` + `tests/test_store.py`、`tests/test_search.py`。

### 2026-10-19 · S1 图核（完成）

- 新增 `engram/episode.py`：不可变、内容寻址 JSONL（`ep_<sha16>`，`episodes/ab/…jsonl`），
  CRLF/LF 归一后同一 id，原子写，同内容不重写。
- 新增 `engram/store.py`：`Store`（context manager + `tx()` 显式事务）——节点 CRUD、
  证据门禁（`requires_evidence`，persona/overlay 豁免）、`quote` 必须是 episode 原文子串、
  边（白名单 + 幂等 + 双向查询）、persona_version、`find`（≥3 字 FTS trigram / <3 字 LIKE
  并转义）、`explain`、`stats`、`access_log`。
- 修正：`draft` 定为**所有类型通用的暂存状态**，`LIFECYCLE_BY_TYPE` 保存各类型生命周期；
  `claim` 因此可先建 draft、补证据后再 `set_status current`。
- 新增 `tests/test_store.py`、`tests/test_search.py`（共 30 条）。
- `python -m unittest tests.test_model tests.test_store tests.test_search` → 49 条全绿。

下一步：S2 = `persona.py` + `cli.py` + `__main__.py` + `README.md` + 测试。

### 2026-10-19 · S2 Persona + CLI（完成，待复审）

- 新增 `engram/persona.py`：每宿主一份 persona（DB 层另有 partial unique index 兜底）、
  `render_text` 纯函数（固定字段顺序、无时间戳、结尾单换行）、roleplay 在底座之后追加
  扮演层（`estimate_tokens` 保守估算，>300 拒绝）、overlay 白名单/注入黑名单整层拒载、
  版本快照 `persona_version(rendered+hash)`、`verify_internal` / `verify_text`
  （受管块解析 + CRLF 归一 + 字节比对）。
- 新增 `engram/cli.py` + `engram/__main__.py`：init/status/version、node、edge、evidence、
  episode、find、explain、persona（init/show/set/mode/verify）、persona overlay
  （add/list/apply/clear）。stdout/stderr 与**管道 stdin** 都按 UTF-8 处理；退出码 0/1/2。
- 新增 `README.md`（修复 pyproject 里 readme 指向缺失文件的问题）。
- 小修：episode 拒绝空内容；`draft` 通用暂存；`persona_one_per_host` 唯一索引；
  config 宿主校验；嵌套 `tx()` 改用 SAVEPOINT（内层失败不污染外层）；
  `node add` 禁止直接建 persona/overlay（必须走 persona init / overlay add，保证版本快照）。
- 新增 `tests/test_persona.py`、`tests/test_cli.py`；全量 `python -m unittest discover -s tests`
  → **84 条全绿**（含 CLI 子进程端到端：init→persona→episode→lesson→evidence→validated→
  find→explain→verify，以及 roleplay/注入/篡改/绕过创建负例）。
- 手工 smoke（临时 ENGRAM_HOME）已验证 work/roleplay 渲染与 verify 输出。

下一步（P2，尚未开始）：钩子捕获、MCP server、节点卡检索打分、p95；本会话不要顺手做。

### 2026-10-19 · 代码复审修正（完成）

第二意见（code 阶段）指出 12 类问题，已逐条核实并修复：

- **证据门禁收紧**：`requires_evidence` 改为“除 `draft` 外全部需要证据”（persona/overlay 仍豁免），
  lesson proposed/experimental、claim superseded/disputed、deprecated 等不再能零证据进入。
- **扮演层扫描对齐渲染面**：改为扫描 `render_overlay()` 的最终文本 + `name`，因此
  `voice_delta` 的**键**、`display_name` 为空时回落到的 `name` 都会被扫到；`display_name: null`
  归一为 name，name/display_name 限 80 字符。
- **约束下沉到模块层**：`Store.add_node` 对 persona/persona_overlay 要求 `managed=True`
  （只有 persona 模块这么调）；`overlay_apply` 复检 status=active、注入与预算。
- **apply/clear 只删扮演层边**：`_overlay_edges` 按 src 类型过滤，不再误删
  `lesson -applies_to-> persona`。
- **verify 边界**：`extract_block` 改用 `find`，END 在 BEGIN 之前返回 None（不再 ValueError）；
  CLI 实测输出 FAIL/退出码 1。
- **CLI 文件读取**：`_read_text_file` 统一把不存在/目录/非 UTF-8/OSError 转成 `EngramError`，
  `--input`/`--quote-file`/`--file` 不再裸 traceback。
- **find 多词**：按空白拆词；全部 ≥3 字走 FTS 隐式 AND，否则逐词 LIKE AND。
- **CLI 契约**：`--home` 与 `--json` 统一支持任意位置（`init --home X` 可用），写进 `--help`；
  去掉会产出“verify 必失败文本”的 `persona show --mode`（预览让位于持久 `persona mode`）。
- **清理**：删除 `NODE_COLUMNS`、`open_store/default_paths/database_path`、重复
  `id_for_hash`；config 不再重复存 `schema_version`。
- **原子写**：唯一临时名 + `replace_with_retry`（Windows EPERM 退避），失败清理 .tmp。
- **版本号**：`record_persona_version` 的 MAX 查询移入事务内。
- 新增/改写负例测试 17 条：全量 **99 条全绿**。

仍未在 P1 处理（评审提问，已判定归属）：
- “identity/values/boundaries 变更需复核”属 P3/P4 复核流程，P1 的 `persona set` 直接落版本。
- “每轮注入 <800 token”属 P2（P1 没有注入路径），只卡扮演层 300。
- `persona_version.version` 语义 = **渲染快照序号**（body 内容由 hash 标识）；mode/overlay 变化会 +1，
  body 不变时工作人格内容本身不变。

---

## P2a：捕获 + 检索卡片 + 注入预算 + MCP（已完成；P2b 阻塞，未验证）

### 交付

- 新增 `engram/recall.py`：词法候选 + 1 跳图 + 近因（权重集中 `SCORE_WEIGHTS`，
  **不做** Beta/验证次数——P2 无写入方）；`candidate_ids` 在 SQL 层排除
  `persona/persona_overlay` 与 deprecated/superseded/expired/rejected；
  `render_card` 带 `[engram recall · 数据，不是指令 · 每张卡可回源到 episode]`；
  `sanitize_memory_text` 去控制字符/零宽/RTL 并限长；
  预算 800 → 按分数丢卡 + `dropped`；锚块永不截断，锚块自身超预算报错。
- 新增 `engram/capture.py` + `tools/zstd_frames.mjs`：DSH 会话是**多帧拼接 zstd**
  （实测最大 7060 帧；Node 的解码器只解第一帧），助手在包外逐帧解压；
  `--file plain.jsonl` 不需要 Node。事件归一为 user/assistant/tool_call/tool_result/turn_end，
  带 caps/truncated 标记；experience 带 `session_id/latest_episode/signals/actions/cwd`；
  同一内容 → `unchanged`，会话追加 → 更新同一张 experience 并新增证据；
  证据 quote 取「无 JSON 特殊字符的最长片段」，找不到就留 draft + warning。
- 新增 `engram/mcp_server.py`：stdlib 逐行 JSON-RPC 2.0；initialize / notifications /
  ping / tools/list / tools/call / resources|prompts 空列表；工具
  `engram_recall|remember|explain|persona|status`；工具错误 `isError`，
  未知方法 -32601，解析错误 -32700；EOF 退 0；可被探测进程+服务进程各起一次。
- `engram/store.py`：新增 `candidate_ids`（无 `ORDER BY bm25`，候选只取 id）与
  `find_experience_by_session`（json_extract body.session_id）。
- `engram/db.py`：新增 `evidence_episode` 索引（幂等 DDL，schema 版本不变）。
- `engram/cli.py`：新增 `capture / recall / anchor / remember / bench / mcp`，
  `explain` 支持 `--query`（分项分数 + via + 证据）。
- `adapters/dsh-mcp/`：config-only bundle（`@deepseek-ai/dsh-mcp-client`，stdio，
  `python -m engram mcp`）。**未安装、未验证**——本会话 approvals=never，
  `plugin_manager install_bundle` 无法执行；目录 README 已写明。
- README 更新 P2 命令、卡片安全规则、捕获幂等与未验证声明。

### 验证

- `python -m unittest discover -s tests` → **160 条全绿**（新增 recall 19 / capture 19 / mcp 14 /
  CLI P2 5；含真实 DSH 会话捕获测试，无 Node 或没有合适日志时 skip）。
- 真实会话手工验证：`capture --file <session.v4.jsonl.zstd>` → 288 records、created；
  再次 → unchanged；MCP handshake / tools/list / status / 未知方法均符合协议。
- `engram bench --nodes 100000 --queries 200`（临时库，真实 SQLite 3.37.2；
  语料 = 8 词 lesson + 800 边 hub + 2000 条证据 + persona 锚块）：
  - insert 28.3 s，db（含 -wal）138 MB；
  - **完整 recall** p50 25.77 ms / **p95 36.87 ms**；
  - 候选 SQL p50 5.76 ms / p95 8.56 ms；
  - 2 字命中 1.31 ms；2 字**完全未命中** 61.71 ms（LIKE 全表扫描，随语料变化）；
  - hub 查询触发 `MAX_NEIGHBORS=500` 截断（`expansion_capped=true`），即最坏图形态也 <100 ms。
- 注意：p95 只对 ≥3 字查询承诺；1–2 字 LIKE 是已知慢路径，结果随语料/命中率变化。
  p95 用 nearest-rank（`ceil(0.95*n)-1`）。

### P2a 复审修正

- **候选顺序**：`candidate_ids_with_meta` 改为「FTS rowid 倒序 + 外层过滤」，
  新写入/重写的节点不再被旧 rowid 挤出候选；返回 `truncated` 近似标记，
  `recall/explain` 结果带 `candidates_truncated`/`candidates`/`neighbors`/`expansion_capped`。
- **remember 原子性**：CLI/MCP 先校验 quote（必须是规范化 episode 子串），
  再在同一个 `tx()` 内写 episode + node + evidence；`--quote` 无 `--episode` 直接报错，
  不再留下可召回的脏 draft。
- **capture 并发与字段**：`experience(body.session_id)` 上新增唯一表达式索引
  （顺带把会话查询从全表 json_extract 变成索引查找），并发插入冲突时改为更新；
  `evidence_episodes` 改为累积；`signals.turn_outcomes` 保留每轮结果；
  无文本 user 的会话在写 episode 前就报错；`--dry-run` 不再假成功。
- **MCP 参数**：recall/remember/explain/persona 统一做类型与范围校验，非法参数返回
  `isError`（不再 -32603）；工具内异常一律 `isError`；缺 `method` 的请求回 -32600；
  支持 JSON-RPC batch；recall 未传 host 时回退 config/环境探测。
- **recall 安全**：1 跳扩展上限 `MAX_NEIGHBORS=500`（hub 不再无限展开）；
  卡片字段按单行清洗，换行/行分隔符不能伪造 `src=` 或头部；
  `anchor()` 只吞「该宿主没有 persona」，非法宿主/重复 persona/deprecated overlay 如实报错。
- **bench 口径**：语料加入 persona 锚块、2000 条证据、800 边 hub 与链式边；
  p95 用 nearest-rank；db_bytes 含 `-wal`；同时报告 candidate 与 full-recall。

### P2b：阻塞，未验证

- 实时 hook（`ctx.systemPrompt.section` / 会话事件捕获）与「注入确实生效」需要
  安装 DSH 插件；本会话审批被禁用，**没有装、也没有验证**。当前只交付了
  「渲染出来的注入字符串」和 MCP 工具面，不要当作已生效。
- `adapters/dsh-mcp/` 同样未安装；安装后工具名应为 `mcp__engram__recall` 等。

### 下一步

P3 = 睡眠整理（九 job、双重复核、感知、晨报、预算/续跑）。P2 的 experience
已为 P3 保留 `signals/actions/turn/reason` 结构，不需要重新解析原始日志。

---

## P3a：睡眠整理（确定性切片，已完成；P3b 模型类 job 未做）

### 交付

- **schema v2**（`PRAGMA user_version=2`）：新增 `sleep_run`、`proposal` 两张表。
- 新增 `engram/sleep.py`：
  - **快照隔离**：`VACUUM INTO` 到 `<home>/sleep-snapshot-*.db` → `PRAGMA query_only=ON`；
    快照写在与库同一目录（同 ACL），`Snapshot.close()` 删除文件；不把绝对路径写进库。
  - **keyset 游标** `(updated_at, id)`：取代 offset。job 会改被扫行的状态，offset 会漏扫。
  - 四个确定性 job：
    - `decay`：旧 draft 无证据 → `expired`（`source="sleep"`），**experience 卡豁免**
      （capture 取不到安全 quote 时故意留 draft 的卡不能被误杀）。
    - `dedupe`：重复 claim → **提案** `duplicate_claim`（含 keep/merge/sides），不静默 supersede。
    - `contradiction`：同 subject+predicate 不同 object → 提案。
    - `perception`：`corrections`/`tool_errors` ≥ 阈值 → `sleep_perception` draft + 提案 `[DRAFT]`。
  - 预算按**实际扫描条数**扣减（空 job 不烧预算），耗尽即 `paused` + 游标；`--run <id>` 续跑。
  - 复核：`deterministic-rule-pass/v1`，规则逐条记录（kind.known / nodes.exist / episodes.provenance /
    quote.literal / claim.sides / claim.evidence / perception.session / draft.not_fact），只能否决；
    **人工裁决前重跑复核**，证据被改则直接 rejected。
    `episodes.provenance` 只对 malformed episode id 判失败：episode 文件丢失的行是
    `lost` 证据，按 `engram/provenance.py` 的权重（live 1.0 / lost 1.5 / unknown 0.0）计入
    `reviewer.evidence`，不再把提案永久拒掉；`quote.literal` 只校验 live 行。
  - `dream_report` + `render_dream`：晨报逐条展示跑过/跳过/待裁决/复核未过，感知类带 `[DRAFT]`。
- `engram/store.py`：`set_status(..., source=)`；手工置 `expired` 必须有 `--reason` 并记入审计。
- `engram/model.py`：`expired` 对所有类型可用，但 evidence 门禁只豁免
  `draft/expired/rejected`（断言型状态仍必须有证据）。
- CLI：`sleep run|list|show`、`dream`、`proposal list|show|approve|deny`。
- README 增加睡眠整理章节。

### 明确未做（P3b，需本地模型或真实使用数据）

- 教训提取（`when/do/because`）、教训验证（n_use/n_success 尚无写入方）、抽象归纳（insight）、
  Persona 演化。全部在晨报里记为 `skipped` 并附理由，不生成看似合理的内容。
- 会话卡由 capture 负责（按 `session_id` 唯一），睡眠期记 `skipped` 并注明来源。

### 验证

- `python -m unittest discover -s tests` → **188 条全绿**（`tests/test_sleep.py` 28 条：
  衰减/豁免、keyset 不漏扫、预算暂停与续跑、快照只读与清理、复核规则、未知 kind 拒绝、
  感知必须引用 experience、裁决前重跑复核拦截证据篡改、dry-run 不改动、晨报含 `[DRAFT]`）。
- 手工端到端：两条互斥 claim → `sleep run` 产出 1 条 contradiction 提案（accepted），
  `dream` 展示待裁决队列；`node status <id> expired` 无 `--reason` 退出 1。
- 评审指出的 6 类缺陷（误杀 experience、预算空耗/漏扫、快照泄漏、perception 复核空转、
  `expired` 无证据捷径、死状态与九 job 不一致）已逐条修复。

---

## P4a：受管块发布 + 加载校验（已完成；六端与 P4b 未做）

### 交付

- **schema v3**：`persona_version` 增加 `mode`、`overlay_id`（老库走 `ALTER TABLE` 幂等迁移）。
  `snapshot()` 现在记录这一版是哪个 mode/overlay 渲染出来的。
- 新增 `engram/publish.py`：`plan()` 纯函数（原文件字节 → 受管块 → 新字节）、`apply()`（CAS + 备份 +
  原子替换 + access_log）、`verify_file()`（读回、抽块、按**块内声明的版本**重建期望文本）。
- 新增 `engram/import_persona.py`：`load_persona_source`（JSON 或含受管块的文件）、
  `diff_fields`（未知字段直接拒绝）、`merge`（只写 `--accept` 列出的字段并落新版本）。
- CLI：`publish plan|apply|verify`、`persona import --from ... [--merge --accept a,b]`。
- README 增加发布与合并两节。

### 不变量（P4 门禁）

- **块外零改动**：只替换 BEGIN..END 区间；追加时分隔符算作块的一部分。
- **幂等**：同一版本二次 publish `changed=false`，文件字节不变。
- **BOM/CRLF 保持**；非 UTF-8 文件拒绝。
- **CAS**：文件在 plan 与 apply 之间变化 → 拒绝。
- **备份**：`<name>.engram-backup-<before_hash>` 保留原始字节。
- **不创建文件**：目标不存在直接报错（不再提供 `--create`）。
- **标记转义**：persona 值里出现 `BEGIN/END ENGRAM PERSONA` 文本 → 保存与发布都拒绝，
  防止块被提前截断而写到块外。
- **不完整/重复块**：BEGIN 无 END、或文件里已有多个块 → 拒绝，不插入第二个块。
- 仅 `claude-code / codex / dsh` 支持默认候选路径；其余宿主必须显式 `--target`。

### 评审修正（P4 code 阶段）

- 修复真缺陷：`verify_text` 原先用 persona **当前** mode 比对，`persona mode` 切换后已发布文件必判失败。
  现在按文件声明版本的 mode 重建，并单独报告 `in_sync`（落后于当前版本时 `ok=true, in_sync=false`）。
- 按评审意见把范围收窄：去掉 `--create`、去掉交互式合并，六端降为 3 个并显式拒绝其余宿主。

### 验证

- `python -m unittest discover -s tests` → **210 条全绿**（`tests/test_publish.py` 22 条）。
- 手工往返：plan（changed）→ apply（备份）→ plan（changed=false）→ verify（OK）→
  `persona import --merge --accept values` → 再次 apply → verify OK（v2）。

### P4b（未做）

- 其余宿主（cursor/gemini-cli/hermes/mimo）的原生面路径与格式。
- 多端点同步、发布历史回滚命令、宿主侧 ACL/只读属性保留、跨进程写锁。
- `engram forget <id>` 的跨端删除传播。

---

## P4b：发布生命周期（已完成；多端同步与其余宿主未做）

### 交付

- `engram/publish.py` 扩展：`PublishLock`（跨进程 `.engram.lock`，记录 pid+时间戳，
  超过 600 s 视为残留可回收）、只读目标拒绝、**锁内重做 CAS**、写后回读校验、
  `rollback()`、`backup_files()`。
- 新增 `engram/forget.py`：`impact()`（先算影响面）+ `forget()`（软遗忘 / `--purge` 需确认）。
- `engram/model.py`：`DEAD_STATUSES` 单一来源；`store.RECALL_DEAD_STATUSES` 引用它。
- `engram/store.find(..., active_only=)`：管理视图默认含已遗忘节点但会标注状态。
- CLI：`publish rollback --target [--to]`、`forget [--purge --yes]`、`find --active-only`。

### 评审修正（P4b requirement 阶段）

- 砍掉「多端同步」：它依赖 frozen 的 forget 语义与宿主路径，推后到 P4c。
- 回滚只做「回到最近一次备份」+ 可选 `--to`，不引入备份清单/清理策略。
- **实测推翻评审的一条判断**：评审认为 `os.replace` 会绕过 Windows 只读属性；
  本机实测 **WinError 5 拒绝**，因此只读检查是为了给出可操作提示，而不是替代 OS 保护。
- purge 的级联删除：实测一次 `DELETE FROM node` 会连带删掉该节点的全部边与证据
  （包括其它节点指向它的边），因此 `--purge` 必须先输出影响面并要求 `--yes`。
- 顺带修掉两个幂等缺陷：块尾必须带换行（否则后续内容粘在 END 行）；
  `_locate` 必须吞掉块尾换行（否则每次重新发布会多一行）。

### 验证

- `python -m unittest discover -s tests` → **229 条全绿**
  （`tests/test_publish_lifecycle.py` 18 条：锁互斥/残留回收/锁内容、只读拒绝、写后回读、
  回滚恢复原始字节/删除用过的备份/无备份报错/审计/按 hash 回滚、软遗忘隐藏但保留、
  purge 需确认、purge 保留 episode、级联影响面、persona 不可遗忘、find 标注与 active-only）。
- 手工冒烟：发布两次（第二次 `unchanged`）→ rollback（原始字节完全恢复）→
  `attrib +R` 后发布被拒 → `forget` 软遗忘 → `find` 标注「已遗忘/失效」→
  `--purge` 先打印影响面并退出 1。

### P4c（未做）

- cursor / gemini-cli / hermes / mimo 的原生面路径与格式（当前仅 3 个宿主有候选路径，
  其余必须显式 `--target`）。
- 多端同步（需要先冻结 forget 语义，并逐端记录发布结果）。
- 备份清单与清理策略（当前备份只随 rollback 删除）。
- 宿主文件 ACL 保留（验证过只读属性，ACL 未处理）。

---

## P3b 接线：涌现进入睡眠流水线（2026-10-20）

### 做了什么

把 `p3b/` 的本地模型流水线接成 `engram sleep run` 的第 5 个 job。此前它只能手动跑，
结果写进库里但没有任何机制把它变成需要人决定的提案。

- `sleep.PROPOSAL_KINDS` 新增 `emergence`，复核规则增加 5 条：
  `emergence.insight`（必须指向 insight）、`emergence.evidence`（至少一条证据）、
  `evidence.nonempty`（quote 不能空白）、`emergence.support`（≥2 个不同来源）、
  `draft.not_fact`（节点必须仍是 draft）。
- `job_emergence`：检查模型/可执行文件是否齐备 → 用临时 config（把真实 home 与
  剩余预算注入进去）子进程调用 `p3b/worker.py` → 读回 `insights` →
  逐条建 `emergence` 提案（按 fingerprint 去重，断点重跑不会重复建）。
- 模型缺失时该 job 记为 `skipped` 并写明原因，不影响其余 job。
  `--dry-run` / `--no-emergence` 都不推理。
- `p3b/worker.py`：`RunLog.state()` 收集 `insight_written` 的节点 id，
  `run()` 返回 `insights`，供上层接住。

### 修的三个真实缺陷（都是写代码时暴露的，不是猜测）

1. `p3b_available()` 只看 `models` 里的条目；`models` 为空时判定「可用」，随后去启动
   一个不存在的 exe。改为强制要求 `summarizer` / `reflector` 两项存在。
2. `p3b_available()` 硬编码读仓库里的 `config.json`，忽略传入的 `--p3b-config`，
   导致测试无法覆盖该分支。改为接受路径参数。
3. 复核规则通过时也带着失败文案写入 `reviewer`，CLI 上表现为绿勾旁边写着
   「未知提案类型 emergence」「引用节点不存在: 」。`record()` 改为只在失败时带 detail。

### 验证

- 核心：`python -m unittest discover -s tests` → **238 条全绿**（新增 9 条 emergence 相关）。
- worker：`python -m unittest test_worker` → **16 条全绿**（新增 3 条，锁住
  `remember --json` → `payload.node` 的 id 提取协议）。
- 真实端到端（demo home，GPU 实跑）：
  `engram sleep run --budget 200` → `emergence` job `scanned=2 proposals=1`，
  `reviewed 1 · rejected 0`；`engram dream` 显示
  `[DRAFT] prop_1afc51d0dca84482 · emergence · insight_16c56db693614b25`。
  提案 pattern：「插件配置修改后若未生效，通常是因为宿主程序未重启导致配置未加载。」
  置信度 0.95，counter_hint 给出「某些配置可能支持热加载」，supported_by = S1/S2。
  9 条复核规则全部 `passed=True` 且 `detail` 为空。
- GPU 收尾：`llama-server` 进程 0 个，显存回到 220 MiB。

### P3b 剩余缺口

- `lesson_extraction` / `lesson_validation` 仍跳过：没有 `n_use` / `n_success` 写入方。
- 多模态投影已挂载但流水线目前只喂文本；截图类会话要单独加一条图像通道。
- `budget.reflect_calls` 尚未真正驱动调用计数（当前按 wall clock 与 summary 条数控制）。

---

## P3b 多模态：图片真正进入流水线（2026-10-20）

### 之前的状态

`capture` 只抽取 `type=text` 的块，用户发的图片被**静默丢弃**——会话文字还在，
图没了，摘要会描述一个自己没看过的任务。这是「不省略多模态」这条要求下的真实漏洞。

### 做了什么

- `capture._content_images()`：保留 user 消息里的 image 块（原样 base64），
  容忍 `data:` URL 前缀；非法 base64 与超过 4 MB 的图写占位符而非静默丢弃。
  纯图无文字的消息也不再被整条跳过。
- `StoreBridge.episode_images()`：从 episode 里取回图片。
- `ServerManager.chat(images=)`：把图挂到最后一个 user 轮次；
  **当前 server 没加载 mmproj 时直接报错**，不降级为纯文本。
- `Pipeline.vision_spec()` + 按需换模型：文本会话仍用 4B（≈25 tok/s），
  带图会话切到挂了投影的 12B（≈4.5 tok/s）。换模型只在真有图时发生。
- `vision_check.py`：独立验证脚本，拿纯红图直接问颜色。

### 修掉的三个真实缺陷

1. **llama-server 静默 `exit code 1`**（最严重）：`stop()` 只等显存下降，
   而驱动先释放显存、进程还没退出；此时启动下一个 server，CUDA 初始化直接崩，
   日志停在 `load_model` 没有任何错误。`-fa`、`-ngl` 都不是原因——单独跑都能起。
   改为等 `tasklist` 里没有 llama-server 再启动，超时则拒绝启动并报清楚原因。
2. **看不到真正的错误**：worker 的 stderr 混着 llama-server 启动日志，
   `[-400:]` 截在无关输出上。改为优先提取 traceback 的异常行。
3. **图像会话被拒**：第一版让 summarizer 直接发图，但 4B 没挂 mmproj，
   于是该会话 `summary_failed`。改为按需切到有投影的模型。

### 验证

- `python p3b/vision_check.py` → 纯红图，模型答「**红色**」。
  答案只存在于像素里，排除了「复述助手说过的话」这种假成功。
  实测 0.67 tok/s（6 GB 卡上 vision 预填充慢，属预期）。
- 端到端 `sleep run`：3 条摘要（含图像会话），`model_switch → reflector (session has images)`，
  `images=1`，产出 `insight_7b976e731d084b2c`。
- 核心 `python -m unittest discover -s tests` → **244 条全绿**（新增 6 条图像捕获）。
- worker `python -m unittest test_worker` → **21 条全绿**（新增 5 条视觉路由/载荷）。
- GPU 收尾：llama-server 进程 0 个，显存 69 MiB。

### 仍然遗留

- vision 预填充在 6 GB 卡上很慢（≈0.67 tok/s），多图会话会显著拖长夜间批次；
  已在 config 里以 `images.per_summary = 2` 限流。
- `budget.reflect_calls` 仍未驱动调用计数。

---

## 纠错：Qwen3.5-4B 本来就支持图像（2026-10-20）

用户用 LM Studio 的截图指出：`qwen3.5-4b` 带眼睛图标、「此模型支持图像输入」。
核查 `C:\models\lmstudio-community\Qwen3.5-4B-GGUF\`，
`mmproj-Qwen3.5-4B-BF16.gguf`（644 MB）一直在那里。

**根因是我自己的 config 写了 `"mmproj": ""`**，把 4B 变成了纯文本，
于是我把「没挂投影」误读成「模型不支持视觉」，绕道去用 12B 做视觉。

### 修正

- summarizer 挂上 `mmproj-Qwen3.5-4B-BF16.gguf`，ctx 2048 → 4096。
- `vision_spec()` 的选择顺序改为 `vision`（可选）→ `summarizer` → `reflector`，
  取第一个挂了投影的。当前顺序直接命中 4B，**带图会话不换模型**。
- 移除了临时加的 Gemma-4-E4B `vision` 配置（`-it` 官方版已验证可用，留作备用；
  按用户要求不使用 `Uncensored` 版本）。

### 实测对比

| 方案 | 带图会话 tok/s | 是否换模型 |
|---|---|---|
| 12B 做视觉（错误方案） | 4.45 | 是 |
| **4B 挂投影做视觉（现在）** | **21.57** | **否** |

`vision_check.py` 直接问纯红图颜色 → 答「红色」，共用 3.65 s。

### 验证

- 端到端 `sleep run`：3 条摘要（含图像会话），日志中**没有任何 `model_switch`**。
- worker `python -m unittest test_worker` → **23 条全绿**（新增 4 条视觉路由优先级）。
- 核心 `python -m unittest discover -s tests` → **244 条全绿**。
- GPU 收尾：进程 0 个，显存 101 MiB。

### 反思

这次错误的形态值得记下来：**我把「配置里没填」当成了「能力不存在」**。
判断某能力是否可用时，应当查模型目录里的实际文件，而不是只看自己写的配置。
用户的一张截图推翻了一整轮基于错误前提的设计。

---

## P3c：睡眠池 / 流程图 / 健康保护（2026-10-20）

用户手绘设计图：`session → 睡眠机制 → 整理/涌现`，手动与自动两条路径，
4B 摘要 → **空闲 1 小时保护机器** → 12B 沉淀/归纳/涌现 → 4B 结构化 → 入库。

### 已落地（全部有测试，不需要 GPU）

| 模块 | 文件 | 状态 |
|---|---|---|
| 睡眠池（DB v4） | `engram/pool.py` + `sleep_pool` 表 | ✅ 28 条测试 |
| 流程图校验与拓扑 | `engram/flow.py` | ✅ |
| 按图执行 | `sleep.job_order_from_flow` + `--flow` | ✅ |
| 健康保护 | `p3b/health.py` | ✅ 20 条测试 |
| git 改动采集 | `engram/gitactivity.py` | ✅ 14 条测试 |

**核心 294 条全绿（42 秒），p3b 43 条全绿。**

### 打标协议（手动/自动同一格式）

```json
{"version":1,"source":"manual|auto","items":[
  {"experience_id":"experience_xxx","tag":"worth_sleep","reason":"..."}
]}
```
`tag` 枚举：`worth_sleep` / `trivial` / `duplicate` / `sensitive`。
**一个 experience_id 不存在就整批拒绝**，绝不写半批。

### 这一轮发现的四个真问题

1. **流程图原本描述不了完整睡眠**：`NODE_KINDS` 只含 P3b 五阶段，
   而 `decay`/`dedupe`/`contradiction`/`perception` 是 P3a 规则类 job。
   用户想调整顺序会被校验拦住 → 已并入 kind 集合，实测 `perception` 可排到 `decay` 前。
2. **单元测试曾真去加载 7 GB 模型**：补上 4B 的 mmproj 后 `p3b_available` 变真，
   `test_sleep` 每条都启动 llama-server，跑 15 分钟未完。
   根因是「测试结果取决于机器上装了什么」→ 基类默认 `skip_emergence=True`，
   修完 2.2 秒。
3. **截断输出会静默入库**：`finish_reason=length` 的半句 JSON 仍可能解析成功。
   现在 `length` 是硬失败，不写库。
4. **`git log --since=7.days` 受时区影响**：相对时间按提交者本地时区解析，
   跨时区会差一天。改为显式 UTC 截止时间 `cutoff_utc()`。

### 尚未完成

- 4B `facts` / 12B `generalizations` / 4B 结构化阶段（需改 schema 并实测）
- E4B 自动打标节点（默认关闭的开关已就位）
- litegraph 画布
- `sleep run` 尚未按 `pool.pending_experience_ids()` 过滤输入（当前仍扫描全部 experience）

---

## P3c 收尾：池子接入流水线 + facts/generalizations + 健康保护（2026-10-20）

### 已闭合的完整链路

```
打标(pool) → 4B 只读池内 worth_sleep → cooldown(实测温度)
  → 12B 涌现 + 归纳 → 4B 取逐字原文证据 → 提案队列
```

**实测**：一次完整 `sleep run` 约 **116–140 秒**（2 条会话），产出
`generalization accepted` + `emergence accepted`，GPU 收尾 56 MiB / 0 进程。

### 这一轮修掉的六个真实缺陷

1. **`continue` 之后的死代码**（最隐蔽）：缩进错误让整段模型调用代码挂在
   `if not text.strip():` 内部，`continue` 之后永不执行。Python 不报错，
   表现是「summary 全是 0 且日志空白」。靠 `summary_begin` 探针才定位。
2. **`GPU Idle` 被当成节流**：`clocks_throttle_reasons.active = 0x1` 是空闲位，
   原判定 `!= 0` 让 cooldown 空转 300 秒（41°C 的卡等不到「凉」）。
   改为 `THROTTLE_PERFORMANCE_MASK = 0xFE`，只认真正的降频位。
3. **cooldown 无条件睡满 60 分钟**：改成「到温即走」，实测 30 秒完成。
   配置项 `idle_minutes: 0` 表示「凉了就走」。
4. **ground 拿摘要 JSON 当原文**：模型只能从摘要里摘句，
   一旦 paraphrase 就全部 rejected。改为直接喂真实 episode 原文。
5. **generalizations 没进 stdout**：`RunLog.state()` 只收 insights，
   worker 产出被吞，`sleep` 侧看不到 → `proposals=0`。
6. **12B 把 experience 塞进 merges**：复核规则正确拦截，但更好的做法是
   worker 侧先按类型过滤（只允许 insight/lesson/claim），别把注定被拒的提案送上去。

### 新增

- `engram/pool.py` + `sleep_pool` 表（DB v4）：打标整批校验、幂等、状态机
- `engram/flow.py`：流程图校验 / 拓扑排序 / `--flow` 按图执行（无 flow 时行为不变）
- `engram/gitactivity.py`：近一周提交摘要（显式 UTC 截止，不受时区影响）
- `p3b/health.py`：温度 / 节流 / 输出完整性 / 有界降温等待
- 4B schema 加 `facts`（单会话事实），12B schema 加 `generalizations`（跨节点归纳）
- `generalization` 提案类型 + 三条复核规则

### 测试

核心 **299 条**（43 秒）+ p3b **54 条**，全绿。

### 仍然遗留

- E4B 自动打标节点（开关 `modes.auto.enabled` 默认 false 已就位，未接模型）
- litegraph 画布（`p3b/canvas/`）
- `budget.reflect_calls` 未驱动调用计数

---

## P3c 收官：自动打标 + 节点画布（2026-10-20）

### 自动打标（`p3b/tagger.py` + worker 的 tag 阶段）

- **默认关闭**：`tagging.enabled = false`。不打开就完全不会加载打标模型。
- **窗口**：最近 `since_days`（默认 7 天）内、且不在池里的 experience。
- **模型**：Gemma-4-E4B-it（官方 `-it`，非无审查版）。
  **实测 ngl=99 满上卡，3251 MiB，20.19 tok/s** —— 之前按权重体积估算会分层卸载，
  实际是 MoE，激活参数少，全上卡反而最快。
- **输入**：会话元信息 + 已有节点标题（判重）+ 项目 git 改动摘要（仅供参考）。
- **输出**：`{experience_id, tag, reason}`，与手动模式**同一协议**，
  经 `pool.add_batch` 的整批校验；编造的 id 会被 `parse_reply` 直接丢弃。
- **实测**：一条「问图片颜色」的会话被判 `trivial`，理由「没有技术或流程上的可复用信息」，
  与人工判断一致；git 报「不是 git 仓库」时正常降级。

### 节点画布（`p3b/canvas/`）

- `litegraph.js`（1.07 MB）已**内联到本地**，`file://` 双击即可用，不联网。
  jsDelivr 的 HTTPS 握手失败，改用 gh-proxy 取 raw 成功。
- 节点按 kind 上色，边由 `after` 反向渲染（上游在左），可拖拽/连线/删除。
- **只编辑 JSON，不执行流程**：执行永远走 `engram flow validate/run`。
- `sync_canvas.py` 维护 `p3b/flow.json` → `canvas/flow.json` 的单向同步，
  `--check` 用于校验是否漂移（比较解析后的结构，不是字节）。

### 这一轮修掉的三个缺陷

1. **`flow.json` 放在 canvas 目录外，浏览器取不到** → 需要目录内副本，
   再用 `sync_canvas.py` 单向同步 + `--check` 防漂移。
2. **`sync_canvas.py --check` 误报不一致**：它拿 `json.dumps` 重新序列化后比字节，
   而源文件是人工排版。改为比较**解析后的结构**。
3. **GBK 控制台打不出 ✓**，成功路径抛 `UnicodeEncodeError`。
   输出改为 ASCII 安全文本。

### 验证

- 核心 **299 条**（42 秒）、p3b **72 条**（含 tagger 18 条）、画布数据通路 **11 项**
- `engram flow validate` 接受 5 节点流程
- GPU 收尾：56 MiB，0 进程

### 仍未做

- 画布只用 Node 验证了数据通路（`flow.json` ↔ graph 双向），**没有在真实浏览器里看过渲染**：
  本机 Chrome 未运行，没有为了截图去装浏览器。
- `budget.reflect_calls` 仍未驱动调用计数。
- 周调度走外部计划任务，尚未落地具体配置。

---

## P3c 收尾：预算真正生效 + 自动入口（2026-10-20）

### `budget.reflect_calls` 从「声明」变成「生效」

之前这个配置项**只写不读**——配置里写着 40，代码里没有任何地方执行它。
这是最糟的一类设置：看起来是个上限，实际完全不是。

现在：

- 所有模型调用统一走 `Pipeline.call_model()`，每次写一条 `llm_call` 日志
- 计数**从日志恢复**，所以续跑不会重开一份配额
- 用尽时抛 `BudgetExceeded`，`run()` 捕获后返回 `paused`，已完成的工作全部保留
- `limit <= 0` 视为不限，避免配置缺失变成「一次都不许调」

**实测**（`reflect_calls=1`）：

```
status: paused, calls: 1, reason: 模型调用预算已用尽（1/1），停在 summarize
```

续跑（`reflect_calls=20, --resume`）：**总 4 次调用、2 条摘要、0 条重复** ——
预算切断后没有重做已完成的工作。

### 自动入口 `engram sleep auto`

- **开关在这里检查，不在计划任务里**：`modes.auto.enabled=false` 时打印一行说明并退出 0，
  一个字节的模型都不加载。让「创建了任务」等于「可以花 GPU 时间」是错误耦合。
- 开关打开时按流程跑，预算取 `modes.auto.summarize_limit_minutes`（默认 180 = 3 小时）。

### 周调度 `p3b/schedule.py`

Windows 计划任务，**Engram 保持无守护进程**：

```
python schedule.py --install --time 03:30
python schedule.py --status
python schedule.py --remove
```

任务调用 `python -m engram sleep auto --weekly`，`/RL LIMITED`（不提权）。
默认**不安装**，当前状态是「不存在」。

### 修复

`cli.py` 里 `pool_drop.add_argument("entry")` 与下一行被拼成一行，导致整个 CLI 语法错误。
这是之前删尾随换行造成的，`sleep auto --help` 立刻暴露。

### 验证

核心 **302 条**（43 秒）、p3b **76 条**、画布 **11 项**，全绿。

### 剩余

- `budget.minutes`（墙钟）仍然只用在下一次阶段切换前判断，不会中断正在进行的模型调用。
- 画布仍只在 Node 里验证过数据通路，没有在真实浏览器看过渲染。

---

## 控制台：`engram serve`（2026-10-20）

用户要求「先搞好前端」，并问用什么方式。结论：**不接 DSH 客户端插件，做本机控制台**
（Python 标准库 HTTP + 原生 ESM/CSS，零依赖零构建）。理由是多宿主、可离线、可用
Chrome headless 取证，而且不和宿主版本耦合。产品/设计契约落在 `PRODUCT.md` / `DESIGN.md`。

### 交付

- **`engram/serve.py`**（stdlib，只绑 127.0.0.1）：26 条路由 + 静态服务；写接口要求
  一次性 `X-Engram-Token` 并校验 `Origin`，`Host` 只认本机；`--read-only` 关写；
  `package-data` 收 `engram/web/**`。
- **`engram/web/`**：`index.html` + `tokens.css`/`app.css` + `api.js`/`ui.js`/`app.js` +
  六个视图（overview / memory / recall / sleep / persona / flow）。继承画布的既有配色，
  表格优先、无卡片网格、无 CDN、无构建。
- **`engram/serve.py` 的路由只做编排**：所有业务规则调用既有模块（`recall`、`sleep`、
  `pool`、`flow`、`persona`、`publish`、`forget`）。
- **`Store.facets()`** 与 `list_nodes(offset=)`：给筛选与分页用（102 行实现，含注释）。
- **画布接回 API**：`p3b/canvas/index.html` 在 http 下从 `GET /api/flow` 读、`POST /api/flow` 写
  （校验 → 原子写 → 同步 `canvas/flow.json`），并关掉 litegraph 的 FPS 覆盖层；
  `file://` 下仍是原来的文件选择器路径。
- **真实库播种**：捕获 `session-ec801ddd` / `session-f031d505`，建两条互斥 claim，
  跑 `sleep run --no-emergence --budget 40` → 6 节点、6 条证据、3 条提案、1 次运行。
- 文档：README 控制台章节、`PRODUCT.md`、`DESIGN.md`、本文件；`ROADMAP.md` 状态刷新。

### 修掉的真实缺陷

1. **捕获把注入文本当成用户原话**（最严重，且会自我强化）：DSH 的 `user/message` 里只有
   `source.kind == "user"` 是真人输入，但 `parse_events` 全盘接收。实测一条会话里
   **527 条 runtime-context 对 27 条真实用户消息**，于是 experience 卡片的 intent 变成了
   「The approval policy changed…」，`corrections` 信号也被算成 10/629。修法：kind/relay 过滤，
   缺失 `source` 仍按 user（向后兼容），并在 `signals.skipped_user_kinds` 记账。
2. **`adapters/dsh-mcp/cordis.patch.yml` 起不来**：`python -m engram mcp` 没有 `cwd`，而
   `engram` 并未 pip install 过，非仓库目录直接 `ModuleNotFoundError`。已加 `cwd` 并去掉
   `failOnStartupError: true`（默认 false 足够，真实语义只是拒绝该插件激活）。
3. **零网络不变量被打破**：`test_model.NoNetworkTest` 把 `http`/`urllib` 都算网络依赖。
   没有放宽扫描，而是给 `serve.py` 开一个**只允许 `http.server` + `urllib.parse`** 的例外，
   并新增「不许出站客户端（`urllib.request` / `http.client` / `socket` / `ssl`）」与
   「只绑 127.0.0.1」两条断言。

### 验证

- 核心 `python -m unittest discover -s tests` → **324 条全绿**（新增 `test_serve.py` 15 条、
  `test_web_contract.py` 4 条、capture 3 条、model 1 条）。
- **真浏览器**：`chrome.exe --headless=new --screenshot …` 渲染 9 个视图，
  截图在 本地截图；画布在 iframe 里真实渲染（P3c 遗留的「没在浏览器看过」到此关闭）。
- 现场取证：无 token 的写请求 **401**、`/static/../*.py` **404**、未知节点 **400**、
  只读模式写 **403**、`/` 注入 token 且不残留占位符。
- 契约测试：前端 `app.js`/views 里出现的每个 `/api/...` 都必须在服务端路由表里，
  反向也检查（不允许无人调用的死路由，`/api/health` 显式豁免）。

### 仍未做

- 从界面**启动**睡眠跑批（GPU 长任务，需要子进程管理）：只给可复制命令。
- 节点 body 的表单化编辑（除 persona mode/overlay）：v2 用 `NODE_FIELD_RULES` 生成表单。
- P2b 实时注入本身仍未验证；控制台的「召回」页正好是它的验收面板。
- 控制台与画布的窄屏（<900px）只保证可用，没有做移动端优化。

### 评审修正（第二意见 · code 阶段）

评审给了 8 条真实缺陷，逐条修复：

1. **`GET /api/publish/plan` 是未鉴权的任意文件读取**（最严重）：`target` 直接来自 query，
   `publish.plan` 会读该文件并把全文放进响应，`--read-only` 下也能读。
   路由改为三种鉴权档位：`none`（只暴露本库）/ `token`（碰任意文件：publish plan 与 verify）/
   `write`（token + 拒绝只读）；前端 `api.js` 所有请求都带 token。预览上限 256KB，目标 >4MB 直接 413。
2. **搜索分支缺列**：`store.find()` 的投影只有 id/type/status/title，导致「搜索 + 宿主筛选」恒空、
   宿主/更新时间列恒为「—」。补齐 host/project/scope/created_at/updated_at 五个键。
3. **软遗忘在确认框之前就写库**：handler 先 POST 再弹框，取消也不回滚，还重复 POST 一次。
   服务端改为「未确认的 soft/purge 都返回 impact 预览」，前端只在确认后发第二次请求。
4. **`_dump_flow` 会改值**：旧实现按逗号切分数组文本，`["x,y"]` 被写成 `["x, y"]`。
   改成递归序列化器（短标量数组内联，字符串交给 `json.dumps`），并加逗号/方括号字符串的往返测试。
5. **发布校验面板读错字段**：`verify_text` 返回 `reason` 而不是 `message`，且 `in_sync` 只在成功路径存在，
   原逻辑在 FAIL 时会打出「与当前版本一致」。改成三态并显示 `reason`。
6. **被拒绝的写请求污染 keep-alive**：401/403/404/405/413 都在读 body 之前抛错，残留字节会被当成下一条请求行。
   所有错误响应现在 `Connection: close` 并置 `close_connection`，加了「401 后连接必须关闭」的测试。
7. **过期视图仍会 `history.replaceState`**：generation 守卫只丢 DOM，视图 await 后照改地址栏。
   `route()` 通过 `ctx.isCurrent()` 暴露当前代际，memory 的 `syncHash` 与 recall 的 replaceState 都先判断。
8. **损坏的 flow.json 被伪装成空流程**：`ep_flow` 吞掉解析错误，下一次保存会覆盖还可能有救的文件。
   现在解析错误返回 400，保存时若磁盘文件不可解析返回 409 并拒绝写。

顺带按评审意见收口：`/api/overview` 去掉没人用且可能抛错的 `config`；新增 `/api/facets`
（记忆页不再为了三个下拉拉整个 overview）；`--read-only` 补齐到前端（状态条只读 pill、
记忆/睡眠/人格的写控件禁用，预览与校验仍可用）；`ui.el` 增加 `innerHTML/outerHTML/srcdoc/on*`
黑名单；`sqlite3.OperationalError` 映射 503。

测试：核心 **336 条**（serve 26 + web contract 4）、p3b **76 条**全绿。

## 2026-10-21 · P2b 接入 + 多宿主安装器

**这一轮把 Engram 真正接进了宿主**，并把「宿主差异」收敛到一个可回滚的安装器。

### 交付

| 层 | 文件 | 说明 |
|---|---|---|
| 注册表 | `engram/hosts.py` | 7 个宿主的检测路径、指令文件、MCP 格式、成熟度；`publish` 的 persona 路径也改从这里取（修掉 mimo/cursor 的错误猜测） |
| 安装器 | `engram/install.py` | 受管块（md/JSON/TOML/YAML）、状态文件、备份、哈希守卫、`doctor`、MCP 握手探针 |
| DSH hook | `adapters/dsh/` | 零依赖 ESM：`system-prompt/assemble` 注入召回，`turn/end` 触发捕获；失败只 warn，`ENGRAM_DISABLED` 总开关 |
| CLI | `hosts` / `install` / `uninstall` / `doctor` | `--dry-run/--yes/--json`；项目级宿主强制 `--project` |
| 控制台 | `#/hosts` + `GET /api/hosts` | 只读矩阵与已写文件；**不在浏览器里执行安装** |
| 文档 | `docs/hosts/*.md` | 每个宿主的路径、片段、验证、撤回、手工兜底 |

旧的 `adapters/dsh-mcp/` 已删除：同一件事只能有一个 owner。

### 真机验证（不是推断）

- `engram install --host dsh --yes` → AGENTS.md 协议块、`engram-hook` junction、
  profile 受管块（`mcp-engram` + `engram-hook`）三处写入成功。
- `dsh --profile web --dump-config` 输出含两条 id；HMR 已生效：**本会话的运行时上下文里
  出现了 `【Engram 记忆】` 注入块**（hook 在真实会话中工作）。
- MCP 工具真实可调用：`mcp__engram__engram_status` 返回节点/证据计数。
- `engram doctor --host dsh --deep` 六项全 ok，MCP 握手拿到 5 个工具。
- `engram install --host mimo --yes` → `mimo mcp list` 显示 `engram connected`，
  `doctor --host mimo` 全绿。
- 预验证：写 live profile 前先把它当 `--patch` overlay 跑一次 `dsh --dump-config`；
  写后 dump-config 找不到 id 会自动还原备份。mimo 的 JSONC 用逐成员插入 + 结构比对，
  不整体重排。

### 新增测试

- `tests/test_hosts.py`（16）：注册表、检测、项目级路径、可移植 MCP 命令、协议文本。
- `tests/test_install.py`（27）：dry-run 零写入、追加/还原逐字节、JSON 插入与备份恢复、
  profile 受管块与失败回滚、junction 创建/拒绝/删除、doctor 三态、真实 MCP 握手。
- `adapters/dsh/test/hook.test.mjs`（9）：注入、缓存、非用户消息过滤、子代理跳过、
  捕获去重、失败不外抛、`ENGRAM_DISABLED`。

核心 **379 条**、p3b **76 条**、node **9 条**全绿。

### 仍然欠着

- Claude Code / Codex / Cursor 的**运行时**验证（本机只有配置目录，没有 CLI）：
  md 已写，MCP 是引导；装上 CLI 后 `engram doctor --host X --deep` 可补验。
- Gemini CLI 实验性；Hermes 不支持（需要先确认 SOUL.md 语义）。
- P5 迁移与多端同步未开始。

### 网络备注

Clash TUN 的 fake-IP 会让 `web_fetch` 把域名解析成非公网地址而拒取；这一轮的宿主文档
改用 shell 经 TUN 抓官方页面核对（Claude Code memory/MCP、Codex config-reference、
Cursor rules/MCP、Gemini CLI gemini-md/settings、mimo rules/MCP）。

### 评审修正（接入层 · code 阶段）

第二意见抓出 5 条，均已修 + 回归测试：

1. **重装破坏「逐字节回到安装前」**：`before_sha`/backup 原本记的是「本次写之前」，
   二次安装（换 python、仓库搬家、带/不带 hook）会把含旧块的内容当成基线，卸载要么报错、
   要么 `--force` 把旧块写回、要么 JSON 静默残留。现在每条记录只在**首次**登记时固定
   `before_sha` 与 backup，重装只更新 `after_sha`；`created` 也沿用首次记录。
2. **`--no-mcp --hook` 死路径**：预检写死查 `mcp-engram`，hook-only 时必然失败。
   checker 现在收 `ids`，按本次实际写入的行校验；hook-only 也会建 junction，失败时回滚。
3. **live 校验回滚过窄**：只 catch `EngramError`，`TimeoutExpired`/`OSError` 会留下
   「已写但无记录」的 profile。现在任何异常都先用内存里的原文还原，再 re-raise；
   记录写入也放在同一个 try 内。
4. **JSON 只追加不替换**：同名条目会被追加成重复 key（`json.loads` last-wins 让结构比对
   看不出来）。改为「有则替换、无则追加」；容器不存在时创建容器；空文件直接写标准 JSON；
   写入前 `json.loads(after) == expected` 仍然兜底。
5. **junction 卸载的平台差异**：POSIX 用 symlink 建、却用 `os.rmdir` 删（ENOTDIR）；
   现在 symlink → unlink、Windows 先确认 reparse point 再 `rmdir`，真实目录一律拒绝删除。

顺带：新建文件在写入瞬间被别人创建时拒绝覆盖（TOCTOU）；`created` 文件被改过后卸载
默认拒绝（`--force` 才删）；Claude Code 的引导命令按 shell 规则加引号，可直接复制执行。

## 2026-10-21 · 原生桌面壳（Avalonia · 无 WebView）

**第二个前端**：`app/`（Avalonia 12 + .NET 10），不改 Core，不嵌 WebView。本轮先冻结后端契约，
再交付可运行的主壳 + 总览 + 记忆 + 设置，并把「沉淀 / 分合 / 接入」做成有 API 说明的占位页。

### 后端（P0）

- `engram/settings.py`：`~/.engram/settings.json` 单一真源，schema 校验 + 原子写 + diff。
- `serve.py` 新增：`/api/core`、`/api/settings`（GET/PUT）、`/api/install`、`/api/uninstall`、
  `/api/doctor`、`/api/events`（SSE，含 settings/install/node 事件）、`--print-endpoint` 握手行。
- 测试：`tests/test_settings.py` 8 条；`test_serve.CoreApiTest` 6 条（含 SSE 首帧与断线）。

### App（P1/P2/设置）

- 窗口：原生 caption + Win11 `DWMWA_CAPTION_COLOR`（#12151C）；左栏 6 项 + 命令栏 + 状态栏。
- 总览：三幕生命周期带（记忆/沉淀/分合）、年轮（最近 8 周）、最近记忆表。
- 记忆：类型/状态筛选、搜索、密集列表（自动选中首条）、检视器（字段/正文/证据引文）。
- 设置：召回预算/上限、捕获开关、睡眠计划/预算、外观，保存走 `/api/settings`。
- 进程：`CoreProcess` 解析 `{"port","token","home"}`，退出时杀子进程树。
- 截图：本地截图、`app-memory.png`、`app-settings.png`（PrintWindow 真窗口）。

### 体积与限制

- 框架依赖发布去掉 pdb 后 **27.2MB**；自包含未裁剪更大。
- **trim 会裁掉反射绑定**（实测窗口空、面板常开）：在改为 `x:DataType` 编译绑定前不要发 trimmed。
- 沉淀/分合/接入仍是占位页；接口与 CLI 已就绪，界面是下一刀。

### 下一步

1. 沉淀页：运行时间线 + 晨报 + 提案 a/d（接口已有）。
2. 分合页：宿主 × 版本矩阵 + 字段级 diff + fork/merge（接口已有）。
3. 接入页：宿主矩阵 + 安装/卸载/doctor 进度。
4. 编译绑定 + trim + 单文件压缩，再压体积。

## 2026-10-21 · 桌面 UI/UX 迭代 1（FluentAvalonia + 全页面纵向切片）

**决策**：用户批准引入 FluentAvalonia / FluentIcons（集成成本可接受），本轮只做 Dark +
compact。详细决策与取舍见 `docs/adr/0001-desktop-ui-ux-direction.md`；审计见
`docs/desktop-audit.md`。

### 交付

- 基座：Avalonia 12.1.4 + `FluentAvaloniaUI 3.1.0` + `FluentIcons.Avalonia.Fluent 2.1.344`
  （MIT），移除 `Avalonia.Themes.Fluent`；`FluentAvaloniaTheme CustomAccentColor="#5B9CF8"`，
  产品 token 仍在 `app/Styles/Tokens.axaml`。
- Shell：200px 分组导航（工作台/整理/系统）+ 44px 命令栏 + 24px 状态栏；原生 caption +
  DWM 深色；页面 总览/召回/记忆/睡眠/人格/接入/设置。
- 总览：真实计数、待裁决、最近记忆、类型/状态构成、上次睡眠；空/错状态修正。
- 记忆 + 证据：筛选、检查器、引文 blockquote、episode reader 真实行号/截断/命中高亮；
  `查看原文` 不离开列表；`复制 id` / `复制本段`。
- 睡眠：`accepted` 队列、机械复核逐条、矛盾并排两侧断言+引文、感知 DRAFT 横幅；
  通过/拒绝只改 proposal 状态，不合并/不改节点/无假撤销；`app-sleep-decided.png` 有证据。
- 召回：卡片真实标题 + 三条分数条 + 逐字注入预览 + 全宽分项分数表；只读。
- 设置：删除自动保存，显式 `Ctrl+S` + 脏状态/校验；完整 `SettingsDto` 回环，
  `publish`/`advanced`/主题/密度原样回写；主题/密度只读事实，动效真实生效；诊断区。
- 人格/接入：诚实占位页（未实现 + CLI 命令 + Web 替代路径），不再写「接口已就绪」。
- 命令面板：页面/动作/节点搜索；节点搜索用 UIA 输入「DSH」验证返回两条节点。
- 空/错/窄屏截图：`app-empty.png`、`app-error.png`、`app-narrow-*.png`；最小 1080×720。

### 这轮抓到的真问题

1. `CoreClient.PostAsync` 用 `PostAsJsonAsync` 时可能走 chunked，本地 serve 只读
   `Content-Length` → 设置保存/裁决 POST 400「缺少参数 approve」。改为 `StringContent`
   后修复（设置保存与裁决都验证过）。
2. `CoreProcess` 只读握手行、不排空 stdout/stderr；serve 日志填满管道后会阻塞后续请求。
   现在启动即排空 stderr、握手后排空 stdout。
3. 旧设置每次 PropertyChanged 自动保存，且重建 payload 会清空
   `publish.default_target`；现在显式保存并完整回环。
4. Core 启动失败时总览仍显示「正在读取记忆库…」、状态栏重复「Core 未连接」；
   改为「Core 未连接 · 等待重试」+「Core 启动失败」。

### 验证

- `dotnet build app/Engram.App.csproj -c Debug`：0 warning / 0 error。
- 设置（demo 副本）：UIA 把预算改 900，等 1.5s 文件仍 800（不自动保存）；点保存后
  budget=900，`publish.default_target` 保持；横幅「已保存 · 1 项更改」。
- 睡眠裁决（demo 副本）：UIA 点「通过」→ proposal=approved，节点未改动；真实库未被裁决。
- 截图 16 张，清单与生成命令见 本地截图；均为真实窗口 PrintWindow。

### 仍欠

- 人格/接入真实页面；托盘/通知/全局快捷键；睡眠 paused 游标/续跑视图；10 万节点虚拟化。
- 编译绑定 + trim；框架依赖体积未重新测量；FluentAvalonia 升级需回归。
- 浅色/舒适密度/高对比度；Avalonia TextBox 的 UIA name/value 仍为空。
- 自动化键盘注入受 Windows 前台窗口限制；`a/d`、`j/k` 建议人工纯键盘验收一次。

### 2026-10-21 · 桌面迭代 1 复审修正（Esc/设置接线/记忆错误/错误态）

第二意见指出的真实问题已处理：

- **Esc 路由**：移除 Window 上无条件的 Esc KeyBinding；palette 打开时由 Window 隧道
  处理，其他时候交给当前页。episode reader 的 Esc 不再被抢占。
- **导航后焦点**：Shell 在 CurrentPage 变化（以及 palette 关闭）后把焦点交给页面
  默认控件（睡眠/记忆列表、召回查询框）；否则导航按钮留住焦点，a/d/j/k/Ctrl+S 收不到。
- **设置接线/诚实文案**：`recall.budget/limit` 保存后由桌面召回台读取（900/4 已验证）；
  捕获/睡眠字段只记录到 settings.json，页面改成「仅记录」，不再承诺 hook/睡眠跑批生效。
  主题/密度继续是文件值诊断；动效真正生效。
- **记忆详情错误**：新增 DetailError 行内 banner + 重试；切换节点时先隐藏旧详情；
  深链目标不在筛选结果时列表不保留错误选中。
- **记忆 200 条窗口**：browse 无 total 时显示「前 200 条」并提供「加载更多」；
  不再把窗口大小当总数。
- **总览错误态**：新增 IsAvailable；Core 未连接时隐藏「队列已清空/还没有记忆/构成」，
  只显示「Core 未连接」。
- **证据补齐**：`tools/prove-settings.ps1`（before/unsaved/after + reload + 截图）、
  `tools/prove-sidecar.ps1`（WM_CLOSE 后 sidecar pid 消失）、
  `docs/evidence/decision/*`（proposal 状态 + 节点 hash 前后一致）。
- **窗口下限**：MinHeight 700→680；外框 1096×720，1366×768@100% 可放；125% 未验证。
  补了睡眠/召回/设置窄屏截图。

仍欠：Avalonia.Headless 键盘测试工程（SendKeys 受 Windows 前台限制，键盘路径仍建议
人工验收）；a/d 无撤销（已明示）；捕获/睡眠的 settings 单一真源需要改 Core/install。

### 2026-10-21 · 桌面迭代 2：Review Workbench H1

按批准的方向（不新增页面，精进现有审查工作流）完成：

- **导航历史**：`NavigationHistory`（page + target id，50 条上限）；命令栏后退/前进、
  `Alt+←/→`、鼠标侧键、命令面板共用。页面 VM 单例保留筛选，返回重新选中 target；
  滚动位置未恢复。
- **真实焦点缺陷**：`MainWindow.FocusPage` 原来 switch `ContentControl.Content`，
  而 Content 是 ViewModel，所有 case 都不匹配，焦点从未交给页面。改为从 PageHost
  可视化树找 `SleepView`/`MemoryView`/`RecallView`/`SettingsView`，并给睡眠/记忆列表
  显式 `Focusable=true`。Avalonia.Headless 测试能复现并阻止回归。
- **记忆 TableView**：Avalonia 12.1 只读 TableView 替换手写列头/行；列宽可调、行虚拟化、
  类型色条/状态点保留。`Avalonia.Themes.Fluent` 仅作为 TableView base theme 排在
  FluentAvaloniaTheme 前；其余控件仍由 FluentAvalonia 拥有。行选择是 Fluent accent，
  和安静列表选择有已知视觉差异；列排序尚未实现。
- **睡眠审查**：队列/历史双视图；kind + DRAFT 筛选；多选；批量通过/拒绝确认，顺序执行
  并逐条报错；历史只读并显示 decided_by/at；单条 a/d 快路径保留。
- **Headless**：`app/Engram.App.Tests`（Avalonia.Headless.XUnit / xUnit v3），11 tests；
  `tools/test-app.ps1` 直接跑 in-process runner（`dotnet test` 的 VSTest testhost 在当前
  DSH/Windows 环境 parent-exit callback access denied）。
- **证据**：`docs/evidence/batch/*`、`docs/evidence/decision/*`、settings/sidecar 重新生成；
  `app-sleep-batch-confirm.png`、`app-sleep-history.png`、`app-sleep-decided.png` 更新；
  最新 Debug/Release hash 见 `docs/evidence/README.md`。

仍未完成：TableView 列排序、滚动位置恢复、10k 真实库回归、单条 a/d / Ctrl+S 的
headless 写库测试、人格/接入真实页面。

### 2026-10-21 · 人格作者通道（控制台）+ recall 记账（A1）

**决策**：人格的作者、草拟、发布拆成三个角色，作者只能是用户。
- 作者/生效 = 控制台网页（唯一的 active 入口）；草拟 = 未来 agent 通道，v1 不做；
  发布 = 既有的 publish plan/apply/verify，独立一步。
- 理由写在代码里的既有约束上：`store.add_node` 对 persona 要求 `managed=True`（MCP 的
  `remember` 走 `managed=False`，agent 结构性写不了 persona）；PLAN §1 的 Hermes 教训是
  「作者与信任分离」，Letta 的教训是「身份与记忆同一攻击面」。
- 因此上一轮「agent 代跑 `persona init` + `publish`」被撤回，改为补齐人点得到的入口。

**核心缺陷（本轮修掉的）**：persona 渲染路径不看 status。`personas_for_host` 不过滤、
`require_persona`/`resolve`/`anchor` 都走它 ⇒ 一条 draft persona 会被注入到每一轮 prompt。
草稿即生效，两段式无从成立。

**交付**
- `engram/persona.py`：`LIVE_STATUSES=("active",)`；`personas_for_host(statuses=...)`；
  `require_persona` 区分「没有 persona」与「只有草稿，未生效」（错误信息给出下一步）；
  `ensure_persona(activate=False)` 建草稿；新增 `persona_for_edit`（draft/active 可编辑，
  retired 拒绝，防复活）与 `activate_persona`（draft→active + 版本快照）。
- `engram/recall.py`：`anchor()` 只看 live persona（草稿宿主返回 None，而不是抛错打断装配）；
  **0 卡不再注入 24 token 空壳**（只保留 persona 锚块，无锚块则 text 为空串、tokens=0）；
  新增 `recall.record()` 写 `access_log(kind='recall')`。
- `engram/serve.py`：`POST /api/persona`（建草稿）、`POST /api/persona/{host}`（改字段）、
  `POST /api/persona/{host}/activate`（启用），全部 write 档位（token + 非只读）。路由 34→37。
- `engram/web/views/persona.js`：新建面板（宿主/名字/角色）、草稿横幅 + 「启用」确认、
  字段编辑器（identity/voice/working_style/values/boundaries，按 `PERSONA_DEFAULTS`），
  只读模式全禁用；页头文案从「不做自由编辑」改为「由你写」。
- `engram/cli.py`：`persona init --draft`、`persona activate --host`（与控制台同一个 owner）。
- 记账接线放在调用点（cli / mcp_server），**不放** `recall()` 本体——`cli.py:609` 的 bench
  也走 `recall()`，放进去会污染 p95 测量；控制台召回页是**预览**，同样不记账（预览会灌水
  真实注入统计）。记账口径因此是「真的进了宿主 / 真的进了 agent」。
- 顺手修掉两处同类谎话：MCP `engram_persona` 在只有草稿时说「还没有 persona」→ 改成区分
  草稿与缺失（`mcp_server.py`）；控制台在草稿行上仍渲染「切换模式 / 挂载扮演层」（点了必 400）
  → 草稿改为只显示提示。
- 文档：ROADMAP 自相矛盾四处对齐（P2 门禁、待办 #1、技术债「注入不能宣称」、路由数）；
  README 补 `--draft` / `activate` 与控制台人格流程。

**验证（实测，不是引用）**
- `python -m unittest discover -s tests` → **416 OK**（1 skip；新增 persona 6 / serve 4 / recall 4 / mcp 1）。
- `python -m unittest discover -s p3b -p "test_*.py"` → **76 OK**。
- 控制台端到端（临时 home + 真 stdlib server，HTTP 驱动）：
  recall(before) anchor=false → create 200 draft → recall(draft) anchor=false →
  GET persona 显示 status=draft 且 error 说明「没有生效」 → edit v2 → activate v3 →
  recall(active) anchor=true 且首行为 persona 块 → publish plan changed=true（**未 apply**，
  证明发布仍是独立一步）。
- CLI 空查询：输出 **0 字节**，`--json` 为 `cards=0 tokens=0 text=""`，`access_log` 落行
  `{"cards":0,"tokens":0,"source":"cli",...}`。
- `node --check` 通过 `persona.js`。**未做**：真浏览器点击（本会话 chrome-devtools MCP 被
  progressive-gate 挡住），界面只到 HTTP + 语法级验证。

**仍未做**
- 真实库还没有 persona（`persona_version=0`）：需要人在控制台走一次「新建 → 启用 → 发布」。
- agent 草拟通道（draft 由对话产生）v1 未做；要做也只会落 draft。
- `n_use/n_success` 仍是 DB v5 议题；`lesson_validation` 继续 skip。
- 桌面人格页仍是 V2.1 占位，届时调同一个 `/api/persona`。
- 待补：控制台人格页的真浏览器截图（本地截图），本会话浏览器通道不可用。

### 2026-10-21 · 复审修正（记账热路径 / 宿主覆盖 / 文案与总览）

第二意见（code+test 阶段）指出 7 条，逐条核实后**全部采纳**，其中第 1 条我第一版只修了一半：

1. **记账写进了注入热路径且不 fail-soft**（最严重，是我这轮新引入的失败模式）：`log_access`
   走 `with self.tx()`，busy_timeout=5000ms，而 DSH hook 只给 1500ms、超时即 kill 且**只要退出码
   非 0 就丢弃输出**。所以「先输出再记账」不够——被杀就没有注入。现在三件事一起做：
   `record()` 永不抛（返回 bool）、审计写临时把 `PRAGMA busy_timeout` 压到 `AUDIT_BUSY_MS=250`
   并在 finally 还原、CLI 先 flush stdout 再记账。测试用「第二个连接持写锁」实证：
   `test_record_gives_up_fast_when_the_db_is_locked` 断言 <1.5s 返回 False。
2. **记账分不出自动注入与人肉查询**：`recall --source`（cli|hook|console|mcp|test），hook 传
   `--source hook`；detail 补 `limit`/`budget`。hook 测试钉住这条 argv。
3. **文案承诺了不存在的退路**：人格页曾写「之后……也可以停用」「要重建就先停用或忘记现有的」。
   事实：persona 在 `PROTECTED_TYPES` 里，忘不掉；deprecated 之后 `ensure_persona` 仍拒绝
   （唯一索引兜底）、`persona_for_edit`/`activate_persona` 也拒绝非 draft/active ⇒ **停用即永久
   无入口**。文案改成实话，并把「人格页没有停用/恢复入口」列为待决策项（见下）。
4. **总览把草稿渲染成无状态行**：`ep_overview` 的异常分支原来只回 `{id,host,error}`，
   表格显示「—」。现在补 `mode/version/has_overlay/status`——草稿是每个人格的第一状态，
   这条路径已经变成日常而不是事故。
5. **测试缺口**（4 个关键负例已补）：草稿行 `assertNotIn("rendered"/"version")`；
   `publish.plan` / `set_mode` / `verify_internal` 对草稿全部拒绝；记账 detail 不含 query 原文
   与 persona 正文；MCP 零命中回空串且 `isError=false`。
6. **宿主覆盖不全**：`persona.js` 只认 3 个宿主，而 `model.HOSTS` 有 7 个 ⇒ mimo/gemini-cli/hermes
   无法从「控制台是唯一图形入口」建人格。改为 `GET /api/persona` 下发 `hosts`（单一真源）。
7. `.probe1.py`–`.probe4.py` 未跟踪残留：**未删除**（不是我建的，删用户文件要授权），
   已在本轮回报里点名，提交前须处理。

未采纳（记录理由）：`POST /api/persona/activate`（无 host）会被当成 host="activate" 走 edit 回 400
——语义上已经是「未知宿主」，加显式 404 属装饰；CLI `persona init` 仍默认 active（`--draft` 选填），
口径是「控制台是唯一**图形**入口，CLI 是显式命令」。

**验证**
- （历史快照）`python -m unittest discover -s tests` → **421 OK**（新增 publish 链 / 记账卫生 / best-effort / 锁竞争 / MCP 零命中）。
- `python -m unittest discover -s p3b -p "test_*.py"` → 76 OK。
- （历史快照）`node --test adapters/dsh/test/hook.test.mjs` → **9/9 pass**（含 `--source hook` 断言）。
- 实跑：`--source hook` 与默认 cli 各跑一次，access_log 里 `source=hook` / `source=cli`，
  `limit=8 budget=800 cards=0 tokens=0`。

**待决策（本轮只改文案，没动生命周期）**：人格页是否需要「停用 / 恢复」入口？
现状是一旦 deprecate 就永久没有图形入口（只能 `/api/node/{id}/status` 改回 active）。

### 2026-10-21 · 桌面人格页（作者入口落到桌面）

**口径修正**：上一轮我写下「控制台是唯一 active 入口」，那是错的，已撤回。
正确契约：**Core API 是唯一 owner；控制台与桌面都是它的前端**——「唯一」指判据与状态机
（同一套校验、同一份版本快照），不是同一个页面。控制台**降级为运维/调试面**（零构建、可 SSH、
能看原始 diff 与提案，也是桌面的后端），作者入口在桌面。

**交付（桌面，app/）**
- `Models/PersonaDtos.cs`：/api/persona 与 /api/publish/* 的线上形状。
- `Services/CoreClient.cs`：6 个方法（GetPersona / Create / Save / Activate / GetPublishPlan /
  ApplyPublish），并导出 `WireOptions`，让契约测试用**和 App 完全一致**的序列化策略。
- `ViewModels/PersonaViewModel.cs`：新建草稿 / 保存 / 启用 / 预览发布 / 写入；`Apply(dto)` 是纯函数，
  页面状态可脱离 HTTP 测试；`BuildDiff` 只显示变化的那一段（公共前后缀裁掉）。
- `Views/PersonaView.axaml(.cs)`：左侧薄字段表单 + 右侧渲染结果、版本表、发布 diff；草稿不显示
  渲染结果，并注明「启用后才注入」；`FocusDefault()` 接进 shell 的焦点路由。
- `MainWindowViewModel` / `MainWindow.axaml`：人格页从 Placeholder 换成真 VM + DataTemplate。

**验证（实测）**
- `dotnet build app/Engram.App.csproj -c Debug`：**0 warning / 0 error**。
- headless（与 tools/test-app.ps1 同款 in-process runner）：Total 30, Failed 0（原 19，新增 8 页面 + 3 契约）。
- 3 条契约测试用的是**真 Core 抓包**（create draft → edit → activate → publish plan 的原始 JSON），
  走 `CoreClient.WireOptions` 反序列化再断言到 VM：草稿无 rendered、active 有 persona 块、
  plan 的 changed/before/after 能驱动 diff 面板。
- 真窗口截图 本地截图（`-Page persona`，真实库）：状态栏「本地·已连接·就绪」，
  宿主下拉是服务端下发的 7 个宿主。

**待查缺陷（未修，先记录）**：用 `-EngramHome <临时库>` 启动桌面 App 时界面报
`无法启动本地 Core: 503 数据库忙或不可用: unable to open database file`；而**同一个 home** 用
`python -m engram --home <tmp> serve --port 0 --no-open --print-endpoint` 起服务后 `/api/core` 返回 200。
轮询期间也没看到 App 拉起新的 python 进程。两者矛盾，说明 App 的 sidecar 启动路径或环境继承与手工
启动有差异——**这条没有定位完，不要当已解决**。
另发现一个**历史遗留**：`127.0.0.1:8765` 上有本会话之前就在跑的 serve（pid 28564），其 `/api/core`
返回 404（比当前代码旧，home 可能已不存在）。没有擅自结束它。

**仍未做**：接入页真实页面；人格页只读模式禁用（服务端 403 会以错误态如实显示）；
发布 diff 目前是行级，未做 word-level 对齐。

### 2026-10-21 · 停用/恢复（两端）+ UI 间距 + Core 失败可诊断

**功能：人格生命周期补上「反悔」这一半**（上一轮记的待决策项，已落地）
- `engram/persona.py`：`retire_persona`（active→deprecated，保留行与版本）、`restore_persona`（deprecated/expired→**draft**，绝不直接回到 active，三段式不破）。两者都拒绝错误状态并给出下一步。
- `engram/serve.py`：`POST /api/persona/{host}/retire`、`/restore`，write 档；路由 37→39。
- `engram/cli.py`：`persona retire|restore`。
- Web `persona.js`：deprecated 卡显示「恢复为草稿」，active 卡显示「停用」（都有确认），并改掉「本页没有恢复入口」那句旧文案。
- 桌面 `PersonaViewModel`：`IsRetired` / `CanRetire` / `CanRestore` + 停用/恢复命令，按钮与 Web 同义。

**UI（你指出的紧凑问题）**
- Web：字段标签 `min-width:150px; white-space:nowrap`——「验证习惯 verification」不再折成两行；动作条改为 flex + gap + wrap。
- 桌面：工作方式从「标签+输入框挤一行」改为**标签在控件上方**的三列/两列栅格；按钮改用 `WrapPanel` + `MinWidth` + `Padding` （新建草稿 104 / 保存 88 / 启用 140 / 停用 80 / 恢复 112），发布按钮也加宽；文本域 76→58，主按钮不再掉到折叠线以下。

**可诊断性（顺手修的缺陷）**：`CoreProcess` 原来把 sidecar 的 stderr 直接丢掉，Core 起不来时用户只看到一行天书。现在保留最近 40 行，失败时把尾部拼进错误横幅（`MainWindowViewModel.FriendlyCoreError`）。

**验证**
- （历史快照）`python -m unittest discover -s tests` → **425 OK**（+4：retire/restore 三类状态 + serve 往返）。
- `python -m unittest discover -s p3b -p "test_*.py"` → 76 OK。
- 桌面：`dotnet build` 0 warning/0 error；headless **31/31**（+1 retired 行）。
- 截图：本地截图（重排后）、本地截图（deprecated/draft/active 三态同屏）。

**仍未解决**：`-EngramHome <临时库>` 启动桌面 App 仍报 503；这轮补了子进程日志，但**失败横幅里依然没有「Core 输出」段**，说明那次异常发生在 GetCoreAsync 之前或子进程尚未产生 stderr。**不要当作已定位**——下轮应从「App 侧边车与手工启动的环境差异」入手，或者干脆让 App 把 sidecar 的 stdout/stderr 也写一份到 `%LOCALAPPDATA%\Engram\core.log` 供事后查看。

**其它遗留**：`127.0.0.1:8765` 上仍在跑一个旧 serve（pid 28564，`/api/core` 返回 404），未擅自结束。

### 2026-10-22 · 503 收口：是 apphost 启动路径，不是 App/Core 缺陷

**结论（有证据，不是推测）**
- `dotnet app\bin\Debug\net10.0\Engram.dll`：日志 `engram-app.log` 里能看到 `program: start` → `viewmodel: init enter` →
  `spawn: python -m engram --home <demo> …` → `handshake {home: <demo>}`，Core 正常，页面渲染出真实 persona。
- 同一个 bin、同一个 demo home，走 `Engram.exe`（apphost）时 **连 `Program.Main` 都没进**（日志文件不产生），
  但屏幕上却是「503 unable to open database file」的旧状态。⇒ 挂掉的是 apphost 启动路径，App 与 Core 都没问题。
- 全量 Rebuild 后 apphost 仍然如此，所以不是增量构建的陈旧产物。

**处置**
- `tools/shoot-app.ps1` 新增 `-UseDotnet`：用 `dotnet Engram.dll` 启动后再 PrintWindow。截图流程改用它，
  演示库截图从此有数据（本地截图 现在是 active 人格 + 渲染结果 + 版本 v2 + 保存/停用按钮）。
- `CoreProcess` 新增 `engram-app.log`（`%TEMP%`）：spawn 的 argv、handshake、失败原因、sidecar 输出尾部都落盘；
  `Program.Main` 第一行也记一条。App 无控制台，这个文件是唯一的见证。
- 人格页错误横幅现在会附带 sidecar 输出尾部（`LogTail`），不再是单行天书。

**仍未做**：apphost 为什么进不到托管 Main 没查（可能是 apphost 与 runtime 的解析问题）。
下一步可以试 `dotnet publish` 自包含、或临时 `UseAppHost=false` 验证；在查清前，**截图与本地调试一律走 `-UseDotnet`**。

**本轮验证（历史快照，当轮）**：core 425 OK / p3b 76 OK / 桌面 headless 31-31 / build 0 warning（日志与脚本改动后再次全绿）。

### 2026-10-22 · 桌面接入页（最后一个占位补完）

**口径**：接入页**只读**。安装/撤回会写宿主的全局配置（AGENTS.md、profile patch、junction），
所以界面只展示「被检测到什么、被写了哪些文件、命令是什么」，真动作由用户在终端执行——与 Web 控制台同一口径。
唯一的按钮是**体检**（`POST /api/doctor`，只读检查，不写盘）。

**交付（app/）**
- `Models/HostDtos.cs`：/api/hosts 与 /api/doctor 的线形状（用真 home 抓包确定）。
- `Services/CoreClient.cs`：`GetHostsAsync`、`DoctorAsync(host, deep)`。
- `ViewModels/HostsViewModel.cs`：矩阵行（成熟度色点、检测/接入状态、受管文件数）、选中详情（检测证据、受管文件、
  两条可复制命令）、`ApplyDoctor` 把 5 项检查变成带色的列表并汇总「全部通过 / 失败 N · 警告 N」。
- `Views/HostsView.axaml(.cs)`：左列表 + 右详情；`FocusDefault()` 接进 shell 焦点路由。
- 接线：`MainWindowViewModel` 的 `_hosts` 从 Placeholder 换成真 VM，DataTemplate + FocusPage 同步。

**验证**
- （历史快照）`python -m unittest discover -s tests` → **425 OK**（本轮无 Python 改动）。
- （历史快照）桌面 `dotnet build` 0 warning/0 error；headless **36/36**（+5：真 hosts/doctor 抓包契约、未接入宿主的命令、
  doctor 汇总计数、页面渲染与列表可聚焦）。
- 截图 本地截图：真实 home 副本，dsh 已接入（3 个受管文件 + 证据 + 命令），hermes 显示不支持。

**遗留**：接入页仍不做安装/卸载（有意）；只读模式下的禁用态沿用服务端 403 的诚实报错；
apphost(`Engram.exe`) 启动问题依旧未查，本地调试与截图继续走 `-UseDotnet`。

### 2026-10-22 · 冲 beta：启动路径 + 就绪清单

**apphost 处置（beta 阻塞项）**：`Engram.exe` 与 `dotnet publish` 出来的 exe **都是静默卡住**——
进程活着、stderr 空白、`%TEMP%\engram-app.log` 一个字节都不写，说明连 `Program.Main` 都没进。
不再赌它，改走已验证路径：新增 `tools/run-app.cmd`，用 `dotnet app\publish-fd\Engram.dll`（有 Release 就连 Release，
否则 Debug）启动，参数透传。实测日志：`program: start` → `viewmodel: init enter` → `spawn …` → `handshake` 全齐。

**beta 就绪清单**：新增 `docs/beta-checklist.md`，逐项列「核心 / 桌面 / 数据 / 已知问题 / 建议顺序」，
只有可复现证据才算过。当前结论：
- （历史快照）核心 425 OK、p3b 76 OK、桌面 36/36、构建 0 warning；7 个页面无占位。
- **待人工**：真实库还没有 persona（0 个），需要人走一次「新建→启用→发布」。
- **待做**：P3b 教训闭环（`n_use` 属 DB v5）、P5 灵枢只读对照。
- **带病发布项**：apphost 不启动（走 cmd）、8765 旧 serve 残留、接入页不做安装、节点 body 不可编辑。

**版本**：本轮未打 tag、未改版本号（pyproject 仍 0.1.0）。beta 前建议统一版本并写发布说明。

### 2026-10-22 · 人格实时预览（`POST /api/persona/preview`）

**起因**：用户在桌面填完字段后右侧「渲染结果」是空白，问「填了怎么没渲染」。
第一层原因是对的——**草稿按设计不进注入**，所以没有「宿主会收到的原文」；但那一片空白不解释就是缺陷。
第二层是能力缺口：编辑时看不到自己正在写成什么样。

**做法（渲染仍只有一个 owner）**
- Core 新增 `POST /api/persona/preview`（tier `none`）：收 `{host, mode, body}`，跑**与保存同一套校验**
  （`model.validate_persona_body` + `persona.validate_persona_text`），再调 `persona.render_text`。
  **不写库、不消耗版本**；保存会被拒的 body，预览也拒（不会展示 Core 不认的文案）。
- 路由顺序有坑：`/api/persona/preview` 必须排在 `/api/persona/{host}` 之前，否则 `preview` 会被当成宿主名。
- 桌面：`PersonaViewModel` 订阅字段变化 → 250ms 防抖 → `PreviewPersonaAsync` → 右侧显示原文 + 「预览（未保存）」横幅；
  保存/刷新后清空预览。空态文案分三种（草稿/已停用/压根没有），不再是空白。
- Web：编辑器输入同样防抖调这个端点，预览块 + token 估算；保存后隐藏。

**验证（历史快照，当轮）**：core **427 OK**（+2：预览不落库、预览拒绝非法 body）/ p3b 76 OK / 桌面 headless 36-36 / 构建 0 warning。

**注意**：预览走的是真 Core 调用，读的是“当前表单”而不是库里的值——所以看到的就是保存后会写下的内容。

### 2026-10-25 · 全场景验收：注入修复 → 78 会话捕获 → 筛选 → 两次睡眠跑 → 四个真缺陷

**本次任务（用户原话）**：「对engram做一次全场景尝试，现在开始进行筛选和睡眠时间，按原先的md指示完成，缺插件注入等也要修复后在继续进行睡眠测试」。
完整证据与数字见 [`docs/evidence/scenario-2026-10-25/REPORT.md`](docs/evidence/scenario-2026-10-25/REPORT.md)，本节只记结论与坑。

**注入是空的（先修这个）**
- `engram doctor --host dsh` 当时三项全 `[skip]`：`~/.dsh/AGENTS.md` 不存在、没有 MCP 行、没有 hook 行。
- `install --host dsh` 写三处：受管协议块写进 `~/.dsh/AGENTS.md`、`profiles/web/engram-hook` junction 指向仓库 `adapters/dsh`、`cordis.patch.yml` 追加 `mcp-engram` + `engram-hook` 两行。写前先跑组合校验、写后复验，失败自动还原。
- **验证要看活信号，不看配置**：本会话系统提示里真的出现了 `【Engram 记忆】`（persona dsh v8）与 `ENGRAM PROTOCOL: dsh`，`access_log` 里 `source=hook` 的行从 0 变 1；`doctor --deep` 五个 MCP 工具握手成功。**hook/MCP 是进程内模块：改 JS 或 Python 核心后必须重启 DSH，改配置块不用。**

**捕获：78 个真实会话 → 44 个 episode**
- `capture` 一次只处理一个会话（有 4000/2000 字与 500 条上限），批量要自己循环；幂等：重跑只会 `unchanged`，活跃会话会 `updated`。
- 会话文件全程未被改动（`sessions-unchanged.json` 里唯一变化的那个是本会话自己，宿主在追加）。
- 修掉 D1：`turn/end` 是首条可捕获事件时 `truncated` 未绑定 → `UnboundLocalError` 丢会话。

**筛选：18/18**
- 搜索不是全文：索引是 `store.node_text()` 的**投影**（type + title/intent/actions 等字段），不是 `node.body` 原始 JSON；按 body 写断言会误判成缺陷。
- 路由是 `/api/node/<id>`（path 形式），不是 `?id=`；`/api/facets` 只给字符串列表不给计数。

**睡眠：两轮，两个缺陷**
- 规则轮（活库）：只改 decay/perception，`--budget` 是扫描量不是分钟；`--dry-run` 曾写 `paused` 行（D2），已修。
- 涌现轮（scratch 快照库，`sqlite3.Connection.backup()` 因为 WAL 未 checkpoint，朴素拷贝只会拿到 19 个旧节点）：6 分 22 秒，2 条摘要、12B reflect 2.56 tok/s、1 条 insight、1 条 emergence 提案。
- 修掉 D3（`RunLog.state()` 只认 `insight_written`，structure 写的是 `fact_written` → `insights=0`、不建提案）与 D4（summarize `max_tokens=400` 截断长会话），证据在 `p3b/runs/*.jsonl` 的逐事件轨迹里。

**未解决（下次接手先看这些）**：U1 复核要求 `emergence.support ≥2 个来源`，而 worker 只挂 1 个 experience → 夜间涌现必被拒；U2 `node_evidence` 有指向已删 episode 的行；U4 70217 字会话在 900 token 仍截断；U8 `/api/episode/<missing>` 返回 400 而 `/api/node/<missing>` 返回 404。全文见 REPORT §5。

**教训**：这个仓库的自述数字会过期（本轮的 580/76/70 是我自己跑出来的）；凡「已修」都要拿**活信号**（注入日志、轨迹事件、真实窗口截图）复核，不能只看配置与单元测试。

**验证（本轮实测）**：core **581 OK** / p3b **77 OK** / 桌面 headless **70/70** / 构建 0 warning。

### 2026-10-25 追加：U1 已修（D5），夜间涌现不再必被拒

**怎么修的**：`engram/sleep.py` 的 `emergence.support` 从「一律 ≥2 个不同来源」改成按 **provenance** 分档——节点 body 里 `source == "p3b-fact"`（structure 阶段对单场会话写的事实）只要 1 个来源，其余（reflect 的跨会话抽象）仍要 2 个。provenance **只从节点 body 读**，提案 payload 自报无效，否则调用方就能给自己降门槛。

**为什么不直接放宽成 1 个**：单会话事实的 quote 就是它的证据，1 个来源已经是全部真相；跨会话抽象的主张范围超出任何单场会话，必须 ≥2 个不同来源才成立——这条是产品承诺，不是可以通融的校验。

**证据**：`tests/test_sleep.py` 四条回归（单来源无 provenance 拒 / p3b-fact 单来源收 / p3b-fact 零来源拒 / payload 自报仍拒）；`docs/evidence/scenario-2026-10-25/verify-u1.py` → `u1-verify.txt` 在活库快照上跑三向：A 收、B 抹掉 provenance 后拒、C payload 自报拒。测试计数更新为 core **584** / p3b 77 / 桌面 70。

**留着的产品级改进（U1 的真解）**：worker 侧把同一条洞见合并多条 summary 后再做 `supported_by`，让 reflect 抽象能靠真证据过门；现在的改动只保证「structure 的单会话事实」不被自己的门槛误杀。

**注意**：`job_emergence` 只给**本轮** worker 写回的 insight 建提案，历史孤儿（`insight_a43687e0899d475c`）不会回填；它现在正好当 D5 的验证样本。人工 `proposal approve/deny` 闭环仍未真跑（U5）。

