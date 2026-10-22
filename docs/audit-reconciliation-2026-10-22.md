# Engram 对账审计（2026-10-22）

> **历史文档：计数已过时，最新见 [`docs/audit/2026-10-22-full-audit.md`](audit/2026-10-22-full-audit.md)**。
> 本文是 2026-10-22 修复前的对账快照（当时 427 / 9/9 / 36 条 headless / 18 节点），
> 现状口径（2026-10-22 M2 后）为 Python **529**、hook **17/17**、headless **58/58**、路由 **40**、视图 **7**（基线 475/15/46）；
> 各项修复状态见 full-audit §7 状态列。下文分析与结论保留原样，不回写。

对账对象：`PLAN-Engram-v5.md`（原始目标）、`ROADMAP.md`、`README.md`、`DESIGN.md`、
`docs/beta-checklist.md`，与当前实现（`d9ffa0f` + 工作树未提交改动）、真实
`~/.engram` / `~/.dsh` 数据。

桌面 UI 的具体审计与改造记录归 [`desktop-audit.md`](desktop-audit.md)；本文只回答
「目标与实现哪里重合、哪里偏差、哪些缺口本轮修、哪些不做」。

方法：3 个只读子审计（核心 / DSH sessions / 桌面动效）+ Lead 实测。真实库一律用
SQLite `mode=ro` 读取；本审计未运行 `install/publish/capture/serve`，未写
`~/.engram` 或 `~/.dsh`。所有修复验证都在临时 home 上完成。

## 0. 基线快照（修复前）

| 项 | 实测 |
|---|---|
| 核心测试 | `python -m unittest discover -s tests` → **427 OK**（56s） |
| p3b 测试 | `python -m unittest discover -s p3b -p "test_*.py"` → **76 OK** |
| DSH hook 测试 | `node --test adapters/dsh/test/hook.test.mjs` → **9/9 pass** |
| 桌面 headless | 36 条（静态计数）；`dotnet build` 0 warning |
| 真实库 | 18 节点（1 active persona v8、2 current claim、15 draft）、**0 边**、64 条证据、33 条 access_log（27 recall + 6 status_change） |
| episode | 64 文件 / 21.9 MB（单会话最多 16 份近全量快照） |
| DSH | 0.2.1-rc.2；主进程 pid 20052 起于 2026-10-20 18:24:37；hook 受管块 2026-10-21 09:28 装入 |
| DSH sessions | 134 个 v4、59 个 v3、4 个 v1；目录 `sessions/<workspace>/<session-id>/session.vN.jsonl.zstd` |
| 注入记账 | 27 条 recall **全部 `source=cli`，0 条 `source=hook`**；最近 4 条 `anchor=true, cards=0, tokens=583` |

## 1. 对账矩阵

### 1.1 已重合（目标与实现一致，且有测试/实测）

| 目标 | 实现证据 | 结论 |
|---|---|---|
| P1 节点可回源、证据 quote 必须是 episode 原文子串 | `engram/store.py` 证据门禁、`tests/test_store.py`、`capture.safe_quote` | 重合 |
| Persona 每宿主独立；work/roleplay；底座先注入；overlay ≤300 token；越权整层拒载 | `engram/persona.py:176-186,500-503`；`tests/test_persona.py`（38 条） | 重合 |
| 草稿 → 启用 → 发布三段式；停用/恢复 | `persona.activate_persona/retire_persona/restore_persona`；`serve` 4 个路由 | 重合 |
| P4a/P4b 受管块：块外零改动、幂等、CAS、备份、回滚、只读拒绝 | `engram/publish.py`；`tests/test_publish*.py` | 重合 |
| P3a 睡眠：快照隔离、预算、keyset 续跑、确定性复核、提案不静默改真值 | `engram/sleep.py`；`tests/test_sleep.py` | 重合 |
| P6 控制台与桌面共享同一 Core、召回文本逐字一致、写操作 token/Host/Origin 校验 | `app/Services/CoreProcess.cs:53-76`；`engram/serve.py:885-963`；`tests/test_web_contract.py` | 重合 |
| DSH 捕获：v4 事件契约、`source.kind`/relay 过滤、幂等、证据 | `engram/capture.py:207-227`；`tests/test_capture.py` | 重合 |
| 注入安全：卡片是数据不是指令、800 预算、0 卡不注入空壳、记账 best-effort | `engram/recall.py:44-73,281-316,326-373` | 重合 |
| 连接失败不阻断会话、`ENGRAM_DISABLED=1` | `adapters/dsh/index.js`；`hook.test.mjs` | 重合 |

### 1.2 真偏差（本轮修，详见 §3）

| # | 偏差 | 证据（修复前） | 处置 |
|---|---|---|---|
| A | 真实长中文消息自动召回恒 0 卡 | hook 把整条消息作为一个 FTS phrase；`node_fts` 是 `tokenize='trigram'`（`engram/db.py:98-102`）。实测整句 0 命中、2-gram 0 命中、**3 字符滑窗 OR 命中**；最近 4 次 recall `cards=0` | 3 字符滑窗 fuzzy 回退 + 卡片标注 |
| B | 运行中的 DSH 仍是安装时 hook，`source=hook` 记账永远缺失 | 进程 10-20 18:24 启动；`--source hook` 10-21 22:46 才加入；HMR 只重载配置、不重载 ESM 模块 | doctor `inject` 证据检查 + 失败 warn + 文档写清重启条件 |
| C | 草稿 `sleep_perception` 进 recall，假设被当记忆 | `DEAD_STATUSES` 不含 draft（`engram/model.py:112`）；真实库 2 条 draft 感知；`sleep.py:1226-1227` 自己写「never appear in recall cards」 | 检索排除 `sleep_perception` 类型 |
| D | fork/seeded 主会话被当子代理跳过 | v4 header 语义：`parentSession`=fork 血缘，`origin`/`delegationDepth` 才是子代理；`dsh-session/lib/types/types.d.ts:71-88` | 统一判据，改 hook + 测试 |
| E | `capture --latest` 会选中子代理会话 | 实测 dry-run 选中子代理 `798ff4c9…` | latest 默认跳过，显式 session 仍允许 |
| F | hook 失败静默：锚块超预算 raise、超时/非零退出无原因 | `engram/recall.py:264-268`；`index.js` stderr 被 `ignore` | stderr 回传 + 每会话一次 warn；锚块超预算分级处理 |
| G | persona 预览固定 v1、不含 overlay，与保存后必然不同 | `engram/serve.py:773`；保存走 `next_version + applied overlay` | 预览按「保存后会写下的内容」渲染 |
| H | install 硬编码 recall 800/6，设置页「重新接入后生效」为假 | `engram/install.py:325`；从未读 `settings.json` | install 读 settings，坏文件回退默认 |
| I | `capture.corrections` 把第二个及以后 user 消息全算纠错 | `engram/capture.py:191-194`；真实卡 13/14 | 保守纠正措辞 + `user_turns_after_first` |
| J | 动效契约无法验证；reduced 样式层失效；Palette 只进不出；TraceMap 无淡入；FadePage 顺序可丢淡入；83ms 文案不实；启动竞态 | `MainWindow.axaml.cs:190-210`；`Tokens.axaml:518-521`；`TraceMap.cs`；`SettingsView.axaml:138` | MotionPlan + reduced 样式 + 进出 + 淡入 + 测试 |
| K | 只认 v4 会话文件，v3 历史静默不可捕获 | `capture.py:391`；实测 59 个 v3 | 版本感知列目录，v3 可捕获并记录 `header_version` |
| L | 文档数字/状态过期 | `beta-checklist.md:9` 写 425；`ROADMAP.md:41` 写 31；`beta-checklist.md:30`/`ROADMAP.md:17` 写 0 persona/14 节点；实际 427/36/1 persona/18 节点 | 文档同步 |

### 1.3 报告但本轮不改（带理由/触发条件）

| 缺口 | 事实 | 为什么不本轮做 |
|---|---|---|
| episode 每 turn 全量重写 O(n²) | 单会话 16 份 × ~620KB；64 文件 21.9MB；`evidence_episodes` 线性增长 | 修法会动「不可变 episode + quote 必须是原文子串」的语义，需要单独设计增量/分段格式 |
| recall 无 project 过滤；`--latest` 跨 project | 10 张 experience 覆盖 engram/test/hearingtool 三个项目 | 需要产品决定「同项目优先还是隔离」；改动会影响跨项目复用 |
| 长会话 500 条 head+tail 截断 | `capture.MAX_RECORDS=500`；2617 事件的会话丢中间过程 | 与 episode 体积问题同源，需一并设计 |
| `p3b/flow.json` 词表 ≠ `sleep.JOB_ORDER` | flow 只有 tag/summarize/cooldown/reflect/structure，JOB_ORDER 是 decay/dedupe/contradiction/perception/emergence；`job_order_from_flow` 静默回退 | 需决定 flow 是「可视化」还是「执行图」；改动会重写 p3b 调度 |
| 睡眠 worker 打开活库写 insight | `sleep.py:1096` 传 home；`p3b/worker.py` 用 `engram remember` 直写 insight | 与「只写 proposal」的隔离声明冲突，属 P3b 设计题 |
| 0 边；1 跳图扩展是死代码 | 15 种关系只有 `applies_to` 有生产写入方（`persona.py:547`）；`contradicts/generalizes` 只在 bench 造边 | 需要睡眠/捕获产出语义边，是大功能 |
| `mode_scope` 无写入方；感知只 2/6 类；pause/incognito 未实现 | `recall.py:179` 只读；`sleep.py:404-415` 只有 correction/tool_error | 属 P3b/P4 规划项 |
| n_use/n_success（DB v5）、P5 迁移/评测 | 无列、无 migrate/评测脚本 | 已在 ROADMAP/beta-checklist/代码注释诚实标注 |
| apphost 不启动、150% DPI、备份清理、ACL | beta-checklist 已知问题 | 与本轮目标无关 |

## 2. 重复 owner / 同一个真相多处

| 主题 | 位置 | 风险 | 本轮处理 |
|---|---|---|---|
| 受管块标记 | `persona.py:34-35` vs `publish.py:160` / `hosts.PERSONA_TAG` | 两套常量可能漂移 | 记录，未合并 |
| 配置面 | `settings.json` / `cordis.patch.yml` / `install.json` / `p3b/flow.json` / `hosts.py` | 设置页承诺与运行时不一致 | install 快照 settings；文档写清边界 |
| 睡眠 job 词表 | `sleep.JOB_ORDER` / `SKIPPED_JOBS` / `flow.NODE_KINDS` / `p3b/flow.json` | `--flow` 静默无效 | 记录，需产品拍板 |
| persona 作者入口 | CLI `persona init` 默认 active vs 控制台强制 draft | 两套判据 | 记录（CLI 是显式命令，未改） |
| 验证入口 | `persona verify`（内部哈希） vs `publish verify`（读回原生面） | 名字相近、语义不同 | 记录 |
| session 卡 | `SKIPPED_JOBS` 说 capture 已完成；`capture.py` 与 `sleep.py` 各有语义 | 两个 owner | 记录 |

## 3. 本轮修复

### P0

1. **召回 fuzzy 回退**（`engram/store.py` / `engram/recall.py`）
   - `cjk_windows(text, size=3, cap=40)`：连续 CJK 段 3 字符滑窗，去重、等距采样。
   - `Store.fuzzy_candidate_ids`：`node_fts MATCH` 的 3 字符窗口 OR，复用 type/status 过滤。
   - `recall._ranked`：仅精确 0 命中时回退；overlap≥2；`lexical=0.5+0.5*overlap/terms`；
     `via.kind=fuzzy`；卡片头标 `· fuzzy k/n`。3 字符窗口是 trigram 的最小可匹配单位。
   - 锚块超预算分级：`budget < anchor_tokens <= 4000` → 只注入锚块 + `warning/over_budget`；
     `> 4000` 仍 raise（防失控）。
2. **DSH 会话判定**（`adapters/dsh/index.js`）
   - `isSubagent = origin==="subagent" || delegationDepth>0`；`parentSession` 不再当子代理；
     同步修正两条旧测试。
3. **capture latest 与格式**（`engram/capture.py`）
   - `read_session_header`（`zstd_frames.mjs --first`）；latest 跳过子代理；
     v3/v1 会话版本感知列目录；`header_version` 落卡；显式 session 仍允许。
4. **动效可验证**（`app/`）
   - `MotionPlan`；reduced 通过 `Window.Styles` 增删 `ListBoxItem{Transitions=null}`；
   - Palette 进入/退出（`DispatcherTimer.RunOnce` 返回 IDisposable；关闭即 `IsHitTestVisible=false`）；
   - FadePage 先清再置 0；TraceMap 180ms 淡入；设置页文案改实话；启动 await 本地设置后再首屏；
   - `MotionTests` 覆盖计划值/降级/页面/面板/TraceMap/列表过渡 + 1 条宽松时间轴 smoke。

### P1

5. **失败可见 + 体检**（`adapters/dsh/index.js` / `engram/install.py`）
   - `runProcess` 返回 `{ok,stdout,stderr,code}`（注入 exec 返回 string 视为成功）；失败每
     session warn 一次，带 stderr 尾部。
   - doctor `inject`：`mode=ro` 读 `access_log`，统计 `source=hook`；0 条时并列提示
     「旧 hook / 超时 / 未被调用」。桌面接入页同步 6 条检查。
6. **核心一致性**（`engram/serve.py` / `engram/capture.py` / `engram/install.py`）
   - 预览按 next version + 当前 mode + applied overlay 渲染；roleplay 无 overlay 与保存同错。
   - `corrections` 只认纠正措辞（疑似），新增 `user_turns_after_first`；intent 去 `/command`。
   - install 读 settings 的 recall budget/limit（坏文件回退 800/6）。
7. **安全/真值**：recall 排除 `sleep_perception`；`settings.py` docstring 与 README 对齐
   「settings 是桌面/控制台来源；hook 参数在 install 时快照」。

### 验证（修复后）

> 以实际运行输出回填；命令见 §4。

- `python -m unittest discover -s tests` → 见 full-audit 状态列
- `python -m unittest discover -s p3b -p "test_*.py"` → 见 full-audit 状态列
- `node --test adapters/dsh/test/hook.test.mjs` → 见 full-audit 状态列
- `dotnet build app/Engram.App.csproj -c Debug` → 见 full-audit 状态列
- `pwsh -NoProfile -File tools/test-app.ps1` → 见 full-audit 状态列
- 临时 home 端到端：hook → `recall --source hook` → `access_log` 出现 `source=hook` 行 → 见 full-audit 状态列
- 真机只读：`doctor --host dsh` 的 `inject` 状态（重启 DSH 前应为 warn）→ 见 full-audit 状态列
- `capture --latest --dry-run` 不再选子代理 → 见 full-audit 状态列

## 4. 复现命令

```powershell
python -m unittest discover -s tests
python -m unittest discover -s p3b -p "test_*.py"
node --test adapters/dsh/test/hook.test.mjs
dotnet build app/Engram.App.csproj -c Debug
pwsh -NoProfile -File tools/test-app.ps1

# 只读真实库（不写）
python -m engram doctor --host dsh
python -m engram capture --latest --dry-run

# 只读取证：access_log 里 hook 与 cli 的条数
python - <<'PY'
import sqlite3, os, json
p = os.path.expanduser('~/.engram/engram.db')
c = sqlite3.connect('file:' + p.replace('\\','/') + '?mode=ro', uri=True)
rows = c.execute("select ts, detail from access_log where kind='recall' order by id desc limit 200").fetchall()
from collections import Counter
print(Counter(json.loads(d or '{}').get('source') for _, d in rows))
PY
```

## 5. 结论

- 方向与 PLAN 重合：节点 + 证据门禁、persona 隔离/三态/扮演层、睡眠快照与提案、
  受管块发布、控制台/桌面共享 Core、DSH 捕获与注入机制都是真的，不是文档工程。
- 但「可验证的闭环」仍空转：0 边、没有 n_use、没有 P5 对照；真实自动召回在长中文
  消息上 0 卡、线上 hook 记账缺失。前两条本轮做了最小修复（fuzzy + 记账可见性），
  后两条是后续 P5/DB v5 的前置。
- 文档层面最大的问题不是缺功能，而是**承诺比证据跑得快**（「HMR 无需重启」「重新接入
  后生效」「预览即保存」「reduced 全生效」）。本轮把这些改成可复现的事实或明确的条件句。
