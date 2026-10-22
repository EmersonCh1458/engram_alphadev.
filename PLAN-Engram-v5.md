# Engram v5：节点化 Persona–经验–教训–睡眠感知（Persona 默认独立 + 工作/扮演开关）

## 0. 定位

替代灵枢，另立一套**节点原生**的记忆底层：Persona 框定经验，经验蒸馏为教训，教训由后续复用验证，睡眠期产出「感知节点」反哺教训与 Persona。Persona **默认每端独立**；需要合并时在接入期用插件显式迁移；**经验池默认共享**。Persona 可切换「工作人格 / 扮演叠加」。

工作名 `Engram`（记忆痕迹），可改。

---

## 1. 调研结论（决定设计的部分）

**Persona**
- Hermes：`SOUL.md` 人写、prompt 首位、会话冻结；`USER.md`/`MEMORY.md` 才是 agent 写。作者与信任分离。
- Letta：persona 当普通可写 block，共享块 last-write-wins → 身份与记忆同一攻击面。
- Character Card V2：版本化 + `{{original}}` 叠加 + 未知扩展保留，是最可移植的工件格式。
- Claude Code：多层拼接不做冲突消解，官方承认矛盾时可能任选。
- 漂移：ContextEcho（arXiv:2605.24279）压缩不重置；Nautilus Compass（arXiv:2605.09863）黑箱检测 AUC 0.83。
- 跨 Agent：同一份 `AGENTS.md` 各工具实际生效 persona 不同，没人能回答「加载了什么」。

**经验 / 教训**
- Voyager 有环境验证门但无退役；ExpeL 有 importance 淘汰但只靠投票；AWM 的工作流会因环境变化失效；A-MEM 有链接与演化。
- **共同缺口**：没人跟踪「这条教训在下次任务里有没有用」——这是可立住的差异点。
- 图检索不是免费午餐：HippoRAG 2 报告简单事实召回上会退化；LazyGraphRAG 索引成本可降到 0.1%。

**睡眠**
- Codex：两阶段 + 沙箱整理器（无网络/无子代理/无记忆工具）+ lease/心跳。
- Gemini Auto Memory：只产 `.patch` 草稿进 inbox，永不直接改。
- Mem0 `/dream`：先 diff 再应用；冲突留人工。
- Chronicle：可下钻到事件/说话人；`[DRAFT]` 不参与确定性回答。
- 灵枢睡眠：影子副本 + 四道门 + git 合并，安全但无「反省→验证」闭环。
- 认知科学可用：CLS、离线重放、图式整合、再巩固、按使用衰减；分期/灵感/Ebbinghaus 普适曲线属过度声称。

---

## 2. 节点模型

| 节点 | 作用 | 关键字段 |
|---|---|---|
| `persona` | 工作人格底座 | id, host, mode, version, identity, voice, working_style, values, boundaries, status |
| `persona_overlay` | 扮演层（戏服） | id, persona_id, name, voice_delta, framing, budget, status |
| `experience` | 会话/任务卡 | host, project, persona_mode, intent, actions, outcome, signals, evidence_episodes |
| `lesson` | 条件化做法 | when, do, because, applies_to, mode_scope, evidence, counterexamples, n_use, n_success, status |
| `skill` | 可执行教训 | recipe, verified_at, source_lessons |
| `insight` | 跨经验模式 | pattern, support, confidence |
| `sleep_perception` | 睡眠期观察（假设） | run_id, kind, about, observation, evidence, proposed_action, confidence |
| `claim` | 事实/偏好/决策（双时间） | subject, predicate, object, valid_from/to, recorded_at, status |
| `entity` | 人/项目/工具 | name, type, aliases |

**边**：`experienced_by`、`in_project`、`produces_lesson`、`derived_from`、`validated_by`、`applied_in`、`generalizes`、`specializes`、`contradicts`、`supersedes`、`applies_to`、`perceived`、`about`、`proposes`、`evidences`。

**闭环**：`Persona → Experience → Lesson →（复用结果）→ SleepPerception → 修订 Lesson / Persona`。

---

## 3. Persona：独立 + 薄 + 工作/扮演开关

**默认 `isolated`**：每宿主一个 persona 节点，互不继承、不做运行时叠加。

**两种模式（小开关）**：

| 模式 | 渲染 | 说明 |
|---|---|---|
| `work`（默认） | 工作人格块 | 只注入底座 |
| `roleplay` | 工作人格块 + 扮演层（`[roleplay overlay]` 段） | 戏服叠在底座上，**不是替换** |

**扮演层规则**：
- 只能改 `voice_delta`（语气/称呼）、`framing`（角色框架）、显示名；**不能改** `values`、`boundaries`、`working_style`（自主度/验证习惯/计划偏好）。
- 底座永远先注入，扮演层后注入并显式标注；预算 ≤ 300 token。
- 冲突时底座胜，冲突写日志；扮演层含工具指令/越权内容则整层拒载。
- 扮演层可 `session` 级临时挂载，也可 pin 到某宿主；切换不改变工作人格版本。

**薄字段**：`identity`（名称/角色）、`voice`（直接/简洁/语言）、`working_style`（自主度、验证习惯、先计划与否）、`values[]`、`boundaries[]`。不做背景故事、情绪风格、角色扮演以外的角色化。

**合并**：仅接入期插件 `engram persona import --from <host|file> --merge`，字段级 diff + 逐项复核；不做自动合成。

**版本与校验**：`spec_version` + `persona_version`；identity/values/boundaries 变更需复核；`engram persona verify --host` 读回原生面、解析受管块、比对哈希，输出实际生效的 mode + persona。

**漂移**：会话首轮注入紧凑锚点；`PreCompact` 后与每 N 轮重新锚定；可选行为探针。

---

## 4. 经验与教训：节点化 + 闭环验证

- **Experience 卡**：意图、上下文、动作、结果（success/partial/fail/unknown）、信号（纠正、工具错误、测试结果、耗时）、证据 episode；带 `persona_mode`。
- **Lesson**：`when / do / because`，`applies_to`（universal/project/host），`mode_scope`（work/roleplay/any），证据、反例，状态 `proposed → experimental → validated → deprecated`。
- **可计算后验**：每次复用写 `applied_in` + 结果，维护 `n_use / n_success`（Beta 后验）；睡眠期据此晋升/降级，无提升则撤销。
- **跨 Agent 迁移**：经验默认共享；教训默认 universal，单端证据标 `host:`；放宽需 ≥2 宿主验证，收窄需反例。
- **模式隔离**：扮演期产生的教训默认 `mode_scope=roleplay`，不晋升通用；睡眠期只有在 work 模式也复现且验证通过，才提议晋升。
- **Skill**：教训 + 配方 → `SKILL.md`，补 `applies_to/confidence/n_use/evidence` 扩展；须真实执行一次才 `verified`。
- **冲突**：同 `entity+predicate` 不相容 claim 双时间并存，状态 `current/superseded/disputed`；`supersedes` 显式操作。

---

## 5. 睡眠感知

**触发**：空闲 / 夜间窗口 / 手动。对 SQLite 快照工作，可中断、可续跑、有预算。
**隔离**：独立进程，无网络、无子代理、无记忆工具、只读快照、只写 proposal。

| Job | 产出 | 默认 |
|---|---|---|
| 去重合并 | claim/experience 合并 | 自动 |
| 矛盾裁决 | 两侧证据 + 可信度提案 | 复核 |
| 抽象归纳 | `insight`（≥N 证据、无反例） | 自动（derived） |
| 会话卡 | experience 卡 + 信号 | 自动 |
| 教训提取 | `lesson`（experimental） | 自动 |
| 教训验证 | 晋升/降级/撤销 + n_use/n_success | 复核（降级可自动） |
| 衰减过期 | expired/superseded，不静默删 | 自动 |
| **感知** | `sleep_perception`：纠正聚集、教训失效、模式串味、Persona 冲突、项目漂移、检索空洞 | 自动（草稿） |
| **Persona 演化** | 版本 diff 提案 | 复核（≥3 感知、≥2 轮睡眠） |

- **双重复核**：提案先由第二代理独立复核（只看证据），再进人工队列；整理器不能自证。
- **感知是假设**：带 `[DRAFT]`，不参与确定性回答；`engram dream` 晨报逐条展示。
- **模式串味检测**：扮演期教训被误用到 work 会话时，感知节点报警并冻结晋升。

---

## 6. 检索与体验

**检索**：词法/向量先召回（flat top-k 保底）→ 1–2 跳或 PPR 重排 → 打分（词法 + 图距离 + Beta 置信 + 近因 + 验证次数 − 陈旧）→ 节点卡打包。图惰性构建、预计算候选。

节点卡：
```
[L12 lesson · validated 4× (n_use=7) · universal · mode:any]
when 改 DSH 插件配置 → do 先改 cordis.yml 再重启
evidence exp_0930_a, exp_1012_b · disputed_by L08
```

- Persona 固定锚块（不进检索）；经验/教训/claim 按需检索；详情 MCP 深取。
- `engram explain <recall>` 给出种子、边、证据、分数。
- `engram init` 自动探测宿主；`engram persona mode work|roleplay --host X [--session]` 一键切换；`engram persona overlay list|apply|clear`。
- 会话内不改文件，显式 `remember now` 才即时写；睡眠后晨报 + 逐条 diff。
- `forget <id>` 全端生效；`pause` / `incognito`；`status` 显示上次睡眠、产出、成本、当前模式。
- 目标：检索 p95 < 100 ms（10 万节点），每轮注入 < 800 token（含扮演层 ≤ 300）。

---

## 7. 存储与架构

- **Core**：Python 3.12 + SQLite（WAL、FTS5、邻接索引）；本地嵌入可选（仅私网，默认关）。
- **表**：`node`、`edge`、`node_evidence`、`persona_version`、`sleep_run`、`proposal`、`publication`、`access_log`、`policy`。
- **episode**：不可变 JSONL，内容寻址 + 压缩。
- **接入**：MCP server（stdio）+ 薄 TS 适配器（DSH 钩子/工具面）。
- **发布**：受管块渲染到各宿主原生面；块外零改动、CAS、备份、单文件单写者；生成型索引只读摄入。

---

## 8. 迁移灵枢

- `engram migrate --from lingshu --dry-run`：SELF → persona；knowledge/contextual → claim/experience；CCG → lesson；保留审计与遗忘日志。
- 双跑只读对照召回与证据链；差异裁决后切换，保留一个版本周期可回退。

---

## 9. 评测

- 检索：LoCoMo / LongMemEval 子集；证据回源；p50/p95。
- 巩固：合并精确率、矛盾裁决准确率、教训验证提升、感知采纳率、成本。
- Persona：独立模式下校验「是否符合各自声明」；加载合规率；长会话漂移；**模式隔离率**（扮演教训误入 work 的比例）。
- 治理：泄露、删除传播、预算、注入样本。
- 体验：复核耗时、注入 token、纠正率变化。

---

## 10. 阶段与门禁

| 阶段 | 交付 | 门禁 |
|---|---|---|
| **P0 调研 + ADR** | 机制调研 v3、节点 schema、Persona/模式规则、威胁模型、评测规格 | 每条命题有出处或实验计划 |
| **P1 图核 + Persona** | node/edge/evidence、SQLite、独立 Persona + work/roleplay 渲染与校验、CLI | 节点可回源；diff 确定；零网络 |
| **P2 捕获 + 检索 + DSH** | 钩子捕获、MCP、节点卡、`explain` | 真实会话可捕获；注入达标；p95 达标 |
| **P3 睡眠** | 九 job、双重复核、感知、晨报、预算/续跑 | 0 条静默真值；可中断；成本可计量 |
| **P4 发布 + 多端 + 合并** | 受管块、加载校验、CAS、六端、`persona import --merge` | 幂等、块外零改动、verify 全绿 |
| **P5 迁移 + 评测** | 灵枢导入、双跑、基准 | 对账通过；套件全绿 |

**v0.1 = P0–P2**。

---

## 11. 风险与假设

**风险**：扮演层越权/串味（字段白名单 + 模式隔离 + 检测）；教训过度泛化（Beta 后验 + scope + 复核）；图膨胀（类型 + 衰减 + 去重）；睡眠成本（预算 + 增量 + 本地模型）；迁移丢数据（只读导入 + 对账）；注入（Persona 与经验分信任层）；Windows 文件语义（EPERM 重试、长路径、CRLF/BOM）。

**假设**：工作名 Engram；Python 核心 + SQLite + MCP；DSH 首发；Persona 默认独立、全局仅靠接入期合并；默认 `work`，`roleplay` 为可选叠加；本地模型默认关；灵枢迁移期只读、之后退役。