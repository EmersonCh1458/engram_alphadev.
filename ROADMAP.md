# Engram 路线图（截至 2026-10-21）

图例：✅ 完成 · 🟡 部分完成 / 未验证 · ⬜ 未开始 · ⛔ 阻塞

---

## 当前位置

```
P0 调研+ADR ──✅── P1 图核+Persona ──✅── P2 捕获+检索+MCP ──✅── P3 睡眠+池+流程 ──✅
                                                            │
        P6 控制台(serve) ──✅───────────────────────────────┤
                                                            │
                 P5 迁移+评测 ⬜ ──────── P4 发布+生命周期 ──✅
```

**当前阶段：P4b 完成；P2b（实时注入）已在 DSH 真机验证机制，并在 2026-10-22 对账中修掉
「真实长中文消息召回 0 卡」「线上 hook 陈旧 / 无 source=hook 记账」「fork/seeded 主会话被误判
子代理」「capture --latest 选中子代理」等问题**。真实库已有 1 个 active persona（dsh v8）和
18 个节点，但仍是 **0 边**；完整偏差/重合清单见
[`docs/audit-reconciliation-2026-10-22.md`](docs/audit-reconciliation-2026-10-22.md)。
多宿主接入层落地；控制台与桌面都有**人格作者通道**（新建=草稿 → 用户启用 → 发布独立一步）。

**V2.2 前端与动效（2026-10-23）**：两端统一 Night Nocturne 令牌（单一表 + 三份副本 + parity 测试）；
Web 采用衬线页题、12px 下限、焦点环与状态词汇；跳过链接、视图切换一次播报、调色盘 combobox/
activedescendant；桌面补上页面级按键守卫与命令面板键盘陷阱；动效统一进 MotionPlan（含有无动画
单表与共享缓动），Web View Transition 改为离屏渲染后换入并把时长对齐 120ms；审计与批次记录见
[`docs/audit/2026-10-23-frontend-uiux-motion.md`](docs/audit/2026-10-23-frontend-uiux-motion.md)。

**V2.3 前端主题与动效补齐（2026-10-24）**：在 Nocturne 之外增加 Daylight 浅色主题——33 键在
`Tokens.axaml` 的 Dark/Light `ThemeDictionaries`、`tokens.css` 的 `:root[data-theme="light"]`
与画布同步声明，深色值零改动；`test_theme_parity` 双主题逐值、`test_theme_contrast` 以 WCAG
公式验证浅色正文/元信息/边界。切换：桌面 `ThemeService` + 设置页预览/保存/离开回滚 + DWM 标题栏；
Web `theme-boot.js` 首帧解析（localStorage > settings.json 注入 > dark）、顶栏按钮与命令面板三态；
画布经 `?theme=` 与同源 postMessage。动效补齐：Web Palette/对话框退出、toast 暂停/关闭/上限、
列表 120ms、`rail/topbar` 不参与淡化、View Transition 异常不误伤页面；桌面 reduced 立即终止
进行中的页面淡入与 Palette 关闭。

**桌面 V2.0（Nocturne）已实现**：Spine / Night Report / Trace Map；真实库仍是 0 边，所以不做全屏图。V2.1 再做状态/遗忘、人格、接入、SSE 与边生成。

**V2.4 前端结构重构（2026-11-10，分支 `refactor/v2.4-ui`）**：以 DESIGN.md 为契约做的第一轮
「审查 → 重构」落地。设计 token 从四份手抄副本改为**单一源**：`design/tokens.dtcg.json`（W3C DTCG）
用 `tools/gen_tokens.py` 生成 `tokens.css` / `Tokens.axaml` / 画布 `<style>` / DESIGN.md §2 表格，
`--check` 进单元测试（ADR 0003；首次生成在 marker 之外逐字节零变化，三端既有差异按白名单保留）。
图标改为 Lucide 子集单源：`design/icons/lucide/*.svg`（ISC）经 `tools/gen_icons.py` 生成 Web
sprite 与 Avalonia `StreamGeometry`，`test_icons` 逐 token 校验绝对路径几何。Web 控制台按 §6 对齐
并抽公共件（`disableAll` / `guardCurrent` / `makeSequencer` / `runAction` / `statusBadge` /
`errorPanel(retry)`）：总览收敛到 ≤3 条待裁决并补 Night Report；记忆 Spine 改为 38px 窗口虚拟化
（`PAGE` 降为取数单位、rowcount/rowindex + roving tabindex）、Inspector 补 Trace Map 与原始 JSON；
睡眠提案页改为双栏工作台 + 跨栏底部唯一操作条（多选、批量确认冻结、逐条 POST 部分失败逐条报）；
人格页唯一铜色主操作 + 未保存离开确认；主题切换广播到画布。桌面端补上主题重算（此前 VM 无
`ThemeService.Changed` 订阅，Daylight 下冻结暗色画刷）、视图最小宽 960 与行高/MinHeight 修正。


---

## 阶段明细

| 阶段 | 状态 | 已交付 | 缺口 |
|---|---|---|---|
| **P0 调研 + ADR** | ✅ | PLAN §1 / §9 / §11 | 无独立评估框架 |
| **P1 图核 + Persona** | ✅ | node/edge/evidence、SQLite+FTS5、每宿主独立 persona、work/roleplay、verify、CLI | — |
| **P2a 捕获 + 检索 + MCP** | ✅ | 多帧 zstd 捕获、节点卡、800 token 预算、`explain`、MCP 五工具、10 万节点 p95 36.9 ms | — |
| **P2b 实时注入** | ✅ | `adapters/dsh/` hook（召回注入 + 捕获）、`engram install --host dsh`、真机验证、recall 记账、0 卡不再注入空壳、**3 字符窗口 fuzzy 回退（长中文不再 0 卡）**、**子代理判据改为 origin/delegationDepth**、**doctor `inject` 检查** | hook/MCP 改代码后必须重启 DSH；注入**效果**仍无长周期样本；`source=hook` 需重启后复核 |
| **P3a 睡眠整理** | ✅ | 快照隔离、keyset 游标、预算续跑、decay/dedupe/contradiction/perception、机械复核、晨报 | — |
| **P3b 模型类 job** | 🟡 | llama.cpp 三阶段（4B 摘要 → 12B 涌现 → 4B 取原文证据）、`emergence` 提案、多模态、断点续跑 | 教训提取/验证缺 `n_use` 写入方；`budget.reflect_calls` 已生效 |
| **P3c 睡眠池 + 流程 + 打标** | ✅ | `sleep_pool`（DB v4）、`flow.json` 校验/拓扑/`--flow`、健康保护、git 采集、E4B 自动打标、litegraph 画布、`sleep auto` 与周调度脚本 | 画布真浏览器渲染已在控制台 iframe 中验证 |
| **P4a 受管块发布** | ✅ | 块外零改动、幂等、CAS、备份、BOM/CRLF、`persona import --merge` | — |
| **P4b 发布生命周期** | ✅ | 跨进程锁、只读拒绝、回滚、`forget` 软/硬删除 | — |
| **P4c 多端** | 🟡 | `hosts.py` 注册表 + `install/uninstall/doctor`；dsh/mimo 实测，claude/codex/cursor/gemini 配置级 | 多端同步、备份清理、ACL 保留；Hermes 未支持 |
| **P5 迁移 + 评测** | ⬜ | — | 灵枢导入、双跑对照、基准套件 |
| **P7 原生 App** | 🟡 | **V2.0 Nocturne**：总览 Today + 待裁决/最近编年/昨夜 Night Report；记忆虚拟化 Spine + Trace Map（证据 + 1 跳）；睡眠 Night Report + 统一操作条；设置居中两栏；占位页安静空态；铜色/衬线/12px 下限；窗口 placement + 960×560 + 1096×720 验证；19 条 headless UI 测试 + P0 批量范围证明 | 人格/接入仍是 V2.1 诚实占位；状态/遗忘、SSE、密集表、高对比/150%、10k 回归未做；全屏图等待 Core 生成边；trim 需先切编译绑定 |
| **P7 接入页** | ✅ | 桌面端只读宿主矩阵：7 个宿主的检测证据、成熟度、受管文件（可逐一撤回的依据）、可复制 install/uninstall 命令、按需只读体检（写一条都不做——写宿主全局配置的动作留给用户在终端执行，与 Web 同口径）；5 条测试（含真 `/api/hosts`、`/api/doctor` 抓包契约） |
| **P7 人格页** | ✅ | 两端对等的作者通道：新建草稿 → 编辑薄字段 → 启用 → **停用/恢复** → 发布（预览 diff + 写入）。桌面：渲染结果、版本表、发布 diff 并排，31 条 headless（含 3 条真 Core 抓包契约测试）；Web：同一 API，三态同屏。**Core API 是唯一 owner**，控制台是运维/调试面而不是二等公民 |
| **P6 控制台** | ✅ | `engram serve`：40 条路由（含人格作者通道 create/edit/activate）、token/Origin/Host 校验、七视图、真浏览器截图、前后端契约测试 | 不启动睡眠跑批；不做 body 表单编辑 |

---

## 各阶段门禁（来自 PLAN §10）

| 阶段 | 门禁 | 现状 |
|---|---|---|
| P0 | 每条命题有出处或实验计划 | ✅ 文档级满足 |
| P1 | 节点可回源 / diff 确定 / 零网络 | ✅ 测试覆盖；零网络例外只给本机控制台，并禁止出站客户端 |
| P2 | 真实会话可捕获 / 注入达标 / p95 达标 | ✅ 捕获与 p95 ✅；注入机制真机验证 ✅；注入成本与命中自 2026-10-21 起可计量（access_log，且 source=hook 能区分自动注入与人肉查询）。n_use 归因仍属 P3b |
| P3 | 0 条静默真值 / 可中断 / 成本可计量 | 🟡 可中断与预算 ✅；recall 成本已计量，睡眠跑批成本仍未计量 |
| P4 | 幂等 / 块外零改动 / verify 全绿 | ✅（单端）；多端 ⬜ |
| P5 | 对账通过 / 套件全绿 | ⬜ |
| P6 | 回源 1 次点击 / 注入预览与 CLI 逐字一致 / 写操作需 token | ✅ 契约测试覆盖 |

---

## 待办优先级（建议顺序）

1. **跑完一圈真实生命周期** —— 真实库已有 1 个 active persona（dsh v8）、18 个节点，但
   `~/.dsh/AGENTS.md` 还没有 PERSONA 受管块、仍是 **0 条边**。先用桌面「预览 → 发布」把
   人格写进原生面，再重启 DSH 复核 `doctor` 的 `inject`，最后用记账数据回答「注入有没有用」。
2. **P5 迁移与评测** —— 灵枢语料 251 文件 / 1.35 MB 仍在被写（含 trash/rejected/shadow），
   先做**只读**双跑对照（放 tools/，禁止写 ~/.engram），写库 importer 等对照结论。
3. **P3b 教训闭环** —— n_use / n_success 在 node 表里**还没有列**（属 DB v5）；
   等记账攒够真实会话再定「什么算用到了」，否则就是 recall.py 自己拒绝的 fake precision。
4. **P4c** —— 其余宿主与多端同步；先冻结 forget 跨端语义。

---

## 已知未处理的取舍（技术债清单）

- `os.replace` 只读行为依平台/版本而异，本机实测为拒绝；其它环境需复测。
- 备份文件只随 rollback 删除，没有清理策略与清单。
- 宿主文件 ACL 未处理（只验证了只读属性）。
- MCP `remember` 可在同一次调用里自造 episode 再引用：只证明「原文子串」，不证明来源。
- 1–2 字查询走 LIKE 全表扫描（10 万节点未命中约 56 ms，属已知慢路径）。
- recall 至今没有长周期样本：access_log 的 recall 行从 2026-10-21 才开始写，
  「注入有效」只能按「注入发生且成本可计量」陈述，不能声称提升了任务表现。
- vision 预填充在 6 GB 卡上只有 ≈0.67 tok/s，多图会话会显著拖长夜间批次。
- 控制台的 node body 编辑、长任务启动、窄屏优化都留到 v2。
- 捕获现在会跳过非 `user` 来源的 `user/message`；旧库里由旧逻辑生成的 experience 卡片标题
  可能仍是被污染的（真实库已用新逻辑重捕获，demo 库不做迁移）。
- **hook / MCP 是进程内模块**：改 `adapters/dsh/` 或 Python 核心后必须重启 DSH；
  `doctor` 的 `inject` 只能在重启后证明 `source=hook`。
- **episode 每 turn 全量重写**：单会话最多 16 份近全量快照（64 文件 / 21.9MB），
  `evidence_episodes` 线性增长；增量/分段格式需要先定证据子串语义。
- **`--flow` 不驱动 sleep 执行顺序**：`p3b/flow.json` 的词表（tag/summarize/reflect/structure）
  与 `sleep.JOB_ORDER` 不同源，过滤为空时静默回退。
- **睡眠 worker 会写活库**（`engram remember` 落 insight）：与「只写 proposal」的隔离声明
  不一致，属 P3b 设计题。
- recall 仍不按 project 过滤；`--latest` 跨 project（现已跳过子代理，但没有项目过滤）。
- 长会话 500 条 head+tail 截断会丢中间过程（有 `truncated` 标记，不是静默）。
- 真实库 0 边：15 种关系里只有 `applies_to` 有生产写入方，1 跳图扩展目前只对 bench/手工边生效。
