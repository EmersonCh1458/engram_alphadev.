# Engram 全量审计 — 2026-10-22

> 范围：Core（Python/CLI/MCP/DSH adapter）、Web 控制台、Avalonia 桌面端、动效契约、既有文档声明。
> 性质：只读审计。本轮不修改任何代码；本文件是唯一新增产物。
> 方法：Lead 亲自跑基线并复核关键路径；3 个只读子代理分别做 Core/安全、Web 控制台、桌面+动效的静态审阅；对子代理的每条 P1 都回读了源码，误报单列在第 4 节。
> 2026-10-22 文档对账修订：只更正计数/状态口径，补第 4.1 节「对前序审计的更正」与第 7 节「修复排期状态」；不改任何审计结论，也**不标记任何项为已修复**（修复在飞行中，完成后另行标记）。

## 0. 结论摘要

1. **安全基线是扎实的**：没有 P0。SQL 全参数化、无 `shell=True`、静态目录有 `resolve()+relative_to` 防穿越、Host/Origin 白名单、`compare_digest`、2 MB body 上限；Web 端 **0 个 innerHTML 类 sink**（`engram/web/js/ui.js:6-14` 主动抛错，`ui.js:42-45` 强制 `createTextNode`），所以"转义风险"这一整类问题在结构上不存在。进程模型上发现 1 个 P1：快速重试连接会并发启动两个 sidecar（D17）。
2. **最大的问题不是漏洞，而是"承诺与实现不一致"**：
   - 桌面端从不传 `--read-only`，却把 `settings.json` 里的只读开关显示成"Core 以只读方式运行"；
   - `forget --purge` 只删 `node` 行，`node_fts` 里的正文还在，而 CLI 文案是"已永久删除"；
   - 动效契约说"系统设置与应用设置**都**生效"，实现却是"应用设置覆盖系统设置"，首次启动默认 `full` 会把 Windows 的"减少动画"吃掉；
   - 既有审计文档的测试数字、视图数、路由数全部过期（见第 4 节）。
3. **性能上有两处结构性成本**：`recall` 在所有候选上先算证据再截断（候选上限 200+500），`capture` 每轮重写整段 session episode（O(session²)）。这两条是"继续优化"里收益最高的。
4. **测试基线已转绿并扩容**：M0–M2 修复后 headless **61/61**（基线 46）、Python **532 OK**（基线 475）、hook **17/17**（基线 15）。此前 `MotionTests.PaletteCloseKeepsHostVisibleThenHides` 在 160 ms 过渡进行中断言终值而失败，已定位为**测试时钟 flake + headless 下 `DispatcherTimer` 不随墙钟推进**；M0-01 改为 `Task.Delay` + `PumpUntil` 后稳定，不是产品回归。动效单一真源等覆盖缺口仍在（M9/M12 → B12）。

## 1. 可复现基线（Lead 实测）

| 命令 | 结果 | 备注 |
|---|---|---|
| `python -m unittest discover -s tests` | **532 tests OK**，50.4 s（M2+WP2 后实测；基线 475，新增 57） | 本轮修订前文档写 421/425/427，均已过期；M0–M2 新增 54 条（core 29 / web 6 / desktop 12 / 其他 7） |
| `python -m unittest discover -s p3b -p "test_*.py"` | **76 tests OK**，0.10 s | beta-checklist 声称 76 OK ✔ |
| `node --test adapters/dsh/test/hook.test.mjs` | **17/17 pass**，668.8 ms（基线 15） | 本轮修订前文档写 "9/9"；M1-02 新增 2 条 adapter 用例 |
| `dotnet build app/Engram.App.csproj -c Debug` | **0 warning / 0 error** | 一次 NuGet EOF 重试后成功（SkiaSharp WebAssembly 包） |
| `tools/test-app.ps1`（headless） | **61 total, 61 pass**（基线 46） | 0 fail / 0 skipped。M0-01 修复 palette 关闭竞态；M2-10 新增 4 条（见 §4.1、§7.2） |
| `python -c "from engram.serve import ROUTES; ..."` | **40 routes**（none 20 / token 3 / write 17） | 2026-10-22 复核：`len(ROUTES)==40`。ROADMAP.md:47 原写 "37 条路由"，本轮已同步为 40 条 |
| `engram/web/views/` | **7 个视图**（overview, memory, recall, sleep, persona, hosts, flow） | 2026-10-22 复核：目录内恰 7 个 `.js`，导航 7 项。README/ROADMAP 原写"六视图"，本轮已同步为七视图 |

## 2. 严重度定义

- **P1**：用户可感知的错误行为，或破坏已写明的契约/隐私承诺；应当排进下一个修复批次。
- **P2**：确定的缺陷或明显的可访问性/性能问题，但不影响主流程正确性。
- **P3**：卫生问题、文案、边界情况、测试覆盖缺口。

---

## 3. 发现

> 各条的当前修复状态见 §7：M1、M2 两批均已修复并附证据；A/B/C 中尚未排期的项见 §5。

### 3.1 Core / CLI / adapter

| ID | 级别 | 位置 | 证据与影响 | 建议 |
|---|---|---|---|---|
| C1 | **P1** | `engram/recall.py:195`（截断在 `:198`） | `_evidence_ids(store, node_id)` 在排序循环里对**每个**候选执行；候选上限 `MAX_CANDIDATES=200`/`MAX_NEIGHBORS=500`（`:35,:37`），截断到 `budget`（默认 6）发生在之后。同一循环还有每节点 `get_node`（`:148,:166`）与每 seed 的 `list_edges`（`:159`）。大图下 ~1400 次查询只为渲染 6 张卡。p95 没有 benchmark 可测（`engram/benchmark.py` 不存在）。✔ | 排序截断后再补证据（top-N），批量 `get_node(id IN …)`；同时补 benchmark 入口。Effort S。 |
| C2 | **P1** | `engram/forget.py:91-96`；`engram/db.py:98-103` | purge 只 `DELETE FROM node`；`node_fts` 是普通 FTS5 表且**没有触发器**（全仓 `grep TRIGGER` 为空），正文留在库里；episode `.jsonl` 也保留（`:102` 文案自己承认）。因此"已永久删除"对 FTS 内容不成立，与"忘记权"承诺冲突。✔ | 同一事务里 `DELETE FROM node_fts WHERE node_id=?`；episode 保留策略写进 DESIGN/CLI 文案，明确是"不可变证据"还是"可清理"。Effort S。 |
| C3 | P2 | `engram/store.py:320-336`；`engram/serve.py:738-748`；对照 `serve.py:723-724` | `replace_body` 只改 title/body/hash/updated_at，**不动 status**；`save_persona` 直接 `replace_body`+`snapshot`。于是编辑一个 `active` persona 立即生效于下一次 recall，没有 draft→preview→activate，和创建接口自己写的 "Create … as a draft. Enabling is a separate user action" 冲突。✔ | 编辑保存时降级为 draft（或拒绝非 draft 编辑），激活单独动作。Effort S。 |
| C4 | P2 | `engram/publish.py:368-382` | 原子写+回读通过后，`store.log_access(...)` 在锁内**无保护**执行；DB busy 时文件已替换却向上报失败，重试又撞 CAS/unchanged。 | 审计写入改为 best-effort 或移出写路径。Effort S。 |
| C5 | P2 | `engram/serve.py:1228`；`engram/db.py:200-210` | 每个请求新建 `Store`，每次 `ensure_schema` 跑 ~20 条 `CREATE … IF NOT EXISTS` + 两个 PRAGMA。固定开销 + 每个请求都可能跑迁移。 | 进程级缓存连接；`PRAGMA user_version` 快路径。Effort S。 |
| C6 | P2 | `engram/capture.py:706`、`:537`、`:34`；`engram/episode.py:67-73` | 每轮把整段 zstd 日志解压（spawn Node 助手）、解析最多 500 条、若字节有变就重写**整段 session** episode；总写入量随轮次平方增长，20 s hook 预算有风险。 | 按轮追加/一个 experience 一个 episode；或写增量并合并。Effort M。 |
| C7 | P2 | `engram/db.py:187-210` | `_migrate` 先 `PRAGMA table_info` 再无条件 `ALTER`，两个首启进程可同时通过、一个报 duplicate column；且所有 CREATE DDL 在 `version > SCHEMA_VERSION` 检查**之前**执行，新版本库会被先改再拒。 | 先读版本；`BEGIN IMMEDIATE`；`user_version` 与 DDL 同事务。Effort S。 |
| C8 | P2 | `engram/install.py:920-950` | `_dsh_check_live` 在 patch/state 写完之后跑 `dsh --dump-config`（timeout=90），缺 id 直接抛错且**不回滚**；两次 90 s 子进程窗口可让安装卡 ~3 分钟。写前校验（`:385-420`）是好的，但写后没有。 | 先验证后提交，或失败回滚 entry；缩短 timeout。Effort M。 |
| C9 | P2 | `engram/capture.py:694-720`；`engram/db.py:44-46` | `find_experience_by_session` + insert/update 无按 session 的锁；唯一索引 `experience_one_per_session` 把竞争变成 `IntegrityError`，且发生在 episode 已写之后。 | `INSERT … ON CONFLICT(session_id) DO UPDATE`。Effort S。 |
| C10 | P3 | `engram/settings.py:156-166` | 读入不校验，只有 `save` 校验（`:169-180`）；手改/截断文件可注入越界值与非法枚举。 | 读入逐键校验并回退默认。Effort S。 |
| C11 | P3 | `adapters/dsh/index.js:43,124,130` | recall 超时 1500 ms 接近 Windows Python 冷启动；超时统一报 "timeout"，`child.kill()` 只杀直接子进程。DB 争用与冷启动在调用方看来都是"0 召回"。 | 区分钟杀原因；考虑 2500 ms + 预热。Effort S。 |
| C12 | P3 | `engram/recall.py:409-459` | `record()` 吞掉所有异常只返回 False，无日志；审计永久损坏与健康 0 行无法区分。 | 首次失败记一条 warning。Effort S。 |
| C13 | P3 | `engram/store.py:555-617` | <3 字符走 `LIKE '%…%'` 扫 `node_fts`；2 字 CJK 查询全表扫。 | 前缀索引或 n-gram 参数调整。Effort S。 |
| C14 | P3 | `engram/cli.py:1791-1809` | 只处理 `EngramError/sqlite3.Error/BrokenPipeError`，其它异常以 traceback + exit 1 逃逸，与用户错误不可区分。 | 兜底 handler，exit 2。Effort S。 |
| C15 | P3 | `engram/serve.py:723-735` | create 返回硬编码 `"status": "draft"`，即使 `ensure_persona` 返回的是已存在 active/retired persona。 | 返回真实行状态。Effort S。 |

已核对无问题：SQL 注入（`store.py:115-133`、`:555-617` 参数化 + FTS 词项加引号）、命令注入、路径穿越（双重 unquote 后 `resolve`+`relative_to`）、token（`compare_digest`，只挂写路由）、反序列化（仅 JSON）。注意写令牌可被本机任意进程通过 `GET /` 读到——这是有意的 CSRF 模型，不是认证。

### 3.2 桌面端（Avalonia）

| ID | 级别 | 位置 | 证据与影响 | 建议 |
|---|---|---|---|---|
| D1 | **P1** | `app/Services/CoreProcess.cs`（全文无 `Exited` 订阅，仅 `Dispose` 杀进程 `:202-210`）；`app/ViewModels/MainWindowViewModel.cs:186-187,199` | `IsConnected=true` 只在启动成功时设一次，之后 Core 死亡（OOM、python 升级、第二个实例抢库）没有任何路径把它翻回 false：每页报连接错误，侧栏仍显示"本地 · 已连接"。✔ | 订阅 `Exited` + `/api/core` 健康探测；翻状态并提供"重连"。Effort S/M。 |
| D2 | **P1** | `app/Services/CoreProcess.cs:73-77`；`engram/serve.py:1284,1307`；`app/ViewModels/SettingsViewModel.cs:117,177-178,254,261` | 启动参数固定 `--port 0 --no-open --print-endpoint`，**从不传 `--read-only`**；`read_only` 只由该 flag 决定。于是 `CoreReadOnly` 永远 false，保存门禁与"只读拒绝"永不触发；但设置页把 `advanced.read_only=true` 渲染成 "true（Core 以只读方式运行）"。用户以为写保护已开，实际所有写操作都成功。✔ | 启动前读设置，true 时传 `--read-only`；做不到就改文案为"仅记录，桌面 Core 不强制"。Effort S。 |
| D3 | P2 | `app/Views/SleepView.axaml.cs:50-88` | 隧道 `KeyDown` 只排除 `TextBox/ComboBox`；焦点在标签按钮、刷新按钮、复选框上时，裸 `a`/`d` 直接批准/拒绝单条提案（批量路径反而有确认框）。 | 改为 `Ctrl+A/Ctrl+D` 或加确认，并把来源限定在提案列表。Effort S。 |
| D4 | P2 | `app/Views/MainWindow.axaml:204-227`；`MainWindow.axaml.cs:97-101,149-247,305-327` | 命令面板是普通 Grid，无 `KeyboardNavigation.TabNavigation="Cycle"`；方向键/Enter/Esc 只挂在 `PaletteInput` 上，点过条目或 Tab 离开后 Enter 失效；打开时既不禁用 `PageHost` 也无焦点陷阱 → Tab 会走进遮罩后的页面控件；关闭时 `FocusPage()` 把焦点丢到页面默认控件而不是唤起前元素。 | 容器级键盘处理 + `TabNavigation=Cycle` + 打开期间禁用/抑制页面焦点 + 保存/恢复焦点。Effort S/M。 |
| D5 | P2 | `app/ViewModels/RecallViewModel.cs:147-150,159-162` | `_hostsLoaded = true` 在 await `/api/facets` 之前置位，catch 只写状态消息；一次瞬时失败会让宿主下拉框整个会话为空且 `RefreshAsync` 不再重试。 | 成功后再置位，catch 里复位。Effort S。 |
| D6 | P2 | `app/ViewModels/RecallViewModel.cs:239,252-285` | `ExplainAsync` 无序列保护；快速两次运行，旧 explain 可能后到并覆盖新查询的 `ExplainRows/ExplainSummary` 与加载态。 | 记录 query + seq，过期结果丢弃。Effort S。 |
| D7 | P2 | `app/ViewModels/MemoryViewModel.cs:255,279-280`；`MemoryView.axaml:45-48`；`MemoryViewModel.cs:344-372` | `offset = Nodes.Count`；每行 `Nodes.Any(row => row.Id == node.Id)` 是 O(n)，每项一次 `Add` → 200 行/页；到 1 万行是 ~1 万次 CollectionChanged 重排 + ~千万次字符串比较，全在 UI 线程。刷新后按 id 恢复选中但没有 `ScrollIntoView`。`LoadDetailAsync` 已用 `_detailSeq` 挡住陈旧响应（无错位），但**无取消**：快速 j/k 会排 2×N 个请求，最后仅一个被采用。 | `HashSet` 去重 + 整体替换/批量通知 + 选中后滚动到可见 + `CancellationTokenSource` 取消在途详情。Effort M。 |
| D8 | P2 | `app/Services/CoreProcess.cs:34,90-100,102,111,154`；`engram/serve.py:1310,1061-1063` | `%TEMP%\engram-app.log` 收录所有 stderr 和"不以 `{` 开头的 stdout"；write 模式启动会打印 `token <boot_token>`，4xx/5xx 请求行含完整查询串（搜索词）。日志 512 KB 轮转，进程退出后仍在。✔（serve 打印/过滤行的具体行为由子代理静态核对） | `--print-endpoint` 下不打印 token；`KeepLine` 跳过 `token ` 行；4xx/5xx 只记路径不记 query；日志改为不落 query。Effort S。 |
| D9 | P2 | `app/Engram.App.csproj:9`；全 app 零 `x:DataType` | `AvaloniaUseCompiledBindingsByDefault=false`，绑定错误在运行时静默（如 `MemoryView.axaml:67` 的 `{Binding !HasNodes}`），没有测试断言绑定警告为零。 | 逐视图启用 compiled bindings + headless 绑定错误门禁。Effort M。 |
| D10 | P2 | `app/Engram.App.Tests/`（46 条 / 7 文件） | 只覆盖状态/契约与 headless 外壳：没有任何写路径（decide/publish/settings save/persona activate）、没有 A/D 单键语义、没有 1 万行分页、没有 sidecar 崩溃/重启、没有 read-only 门禁、没有 Explain 竞态。 | 用 fake client 补 decide/publish/settings 的 headless 流程 + 分页用例。Effort M。 |
| D11 | P2 | `SleepView.axaml.cs:122`；`MemoryView.axaml.cs:78,83,88,93`；`EpisodeReaderView.axaml.cs:18,23`；`RecallView.axaml.cs:41`；`SettingsView.axaml.cs:29` | 8 个 `async void` 剪贴板处理器 + 1 个 `async void` TraceMap 点击处理器无 try/catch；Win32 剪贴板被占用/RDP/无剪贴板时 `SetTextAsync` 在 UI 线程抛出 → 未观察异常终止进程。 | 统一 `SafeCopyAsync` 助手 + catch 写状态栏；点击处理器同样包一层。Effort S。 |
| D12 | P3 | `MemoryView.axaml:21,45` | `SearchBox`/`SpineList` 缺 `AutomationProperties.Name`（按钮与设置页字段都有）。 | 补齐名称。Effort S。 |
| D13 | P3 | `MemoryViewModel.cs:285-286`；`MemoryView.axaml:49-64`；`app/Controls/HighlightTextBlock` | `TypeBrush/StatusBrush` 算了但模板不绑 → 无颜色编码；`HighlightTextBlock` 未被搜索结果使用 → 无命中高亮；`Height="NaN"`（`MemoryView.axaml:19`）是无效设置。 | 绑定画笔/高亮，或删掉死数据。Effort S。 |
| D14 | P3 | `app/Services/CoreProcess.cs:180-186,106-109` | `ReadHandshakeAsync` 对超时与取消都返回 null，取消被报成"Core 没有输出握手行"。 | 取消时抛 `OperationCanceledException`。Effort S。 |
| D15 | P3 | `CoreProcess.cs:73-75,154` | 两个桌面实例 = 两个 Core 进程跑同一 home/DB，共享轮转日志，无单实例守卫；UI 不再是单一事实来源。 | 按 home 加互斥/端口文件探测。Effort M。 |
| D16 | P2 | `app/Views/SleepView.axaml.cs:17,50,90-101`；`app/Views/MemoryView.axaml.cs:15,51,65` | 两页的隧道 `KeyDown` 只放行 `TextBox/ComboBox`。焦点在按钮/复选框上时：Space 会勾选列表选中行、Enter 会打开首条证据，并立即 `Handled=true` → 被聚焦的按钮永远收不到激活键（键盘用户无法用 Space 按"批准/保存"）。静态核对成立。 | 共享 `IsTextInput || e.Source is Button/ToggleButton` 放行；语义键只限定在列表或无非文本焦点时。Effort S。 |
| D17 | **P1** | `app/ViewModels/MainWindowViewModel.cs:160-201`（`:168-171` 启动、`:197` catch 释放）、`:351` | 连接横幅"重试"直接 `await InitializeAsync()`，无 in-flight 守卫（全仓无 `SemaphoreSlim`）：快速点两次可同时启动两个 `serve --port 0`；A 的实例被 B 覆盖后泄漏（端口 + WAL 锁），任一 catch 又会 `_core.Dispose()` 掉另一个的健康进程。 | `SemaphoreSlim(1,1)` + generation；只释放自己启动的进程。Effort S。 |
| D18 | P2 | `app/ViewModels/EpisodeReaderViewModel.cs:150-157` vs `:51,65,82` | `Close()` 不 `++_seq`；关闭时在途的 `GetEpisodeAsync` 仍通过 `seq != _seq` 检查，`Build()` 会把 `Lines/HasLines` 写回已关闭的阅读器（下次打开会重置，因此是隐藏脏状态）。 | `Close()` 里 `++_seq`。Effort S。 |
| D19 | P3 | `app/Views/MainWindow.axaml.cs:110-146`；`app/Views/OverviewView.axaml(.cs)` | `FocusPage` 只匹配 Sleep/Memory/Recall/Settings/Persona/Hosts，Overview 不在列表 → 启动页 `view=null`，`case Control` 是死代码，焦点永远留在导航按钮；OverviewView 也未 `Focusable`（对比 `MemoryView.axaml:7`）。 | 加入 `OverviewView` 并给 `FocusDefault()`；或给 UserControl 兜底焦点。Effort S。 |
| D20 | P3 | `app/Styles/Tokens.axaml:15-16`；`app/App.axaml:5` | `Hover` 与 `Selected` 同为 `#171C1F`，选中行与悬停行无法区分；`RequestedThemeVariant="Dark"` 固定且无 `ThemeDictionaries`，OS 浅色/高对比被忽略（ROADMAP:47 已把高对比列为未做，属已知缺口，不是文档谎言）。 | 选中色与 hover 区分（如 `SelectedStrong`）；后续主题令牌化时补 Light/高对比。Effort S。 |

### 3.3 动效（桌面 + Web）

清单（Lead/子代理已核对）：

| 编号 | 位置 | 过渡 | 时长/缓动 | reduced 行为 |
|---|---|---|---|---|
| D1 | `MainWindow.axaml.cs:247-274` | PageHost Opacity 0→1 | 120 ms CubicEaseOut | Transitions=null, Opacity=1 |
| D2/D3 | `:163-209` | PalettePanel Opacity 0→1 / Y 8→0 | 160 / 180 ms CubicEaseOut | 直接落位 |
| D4 | `:212-244` | 关闭 Opacity 1→0 后隐藏 | 160 ms + 20 ms 宽限 | 立即隐藏 |
| D5 | `Tokens.axaml:512-522` | ListBoxItem Background | 120 ms（声明在错误控件上，见 M2） | 窗口级 style 置 null |
| D6 | `Controls/TraceMap.cs:77-100` | Opacity 0→1 | 180 ms CubicEaseOut | 直接落位 |
| W1 | `web/js/app.js:106-111` | 视图交叉淡入 | UA ≈250 ms | `matchMedia` 跳过 |
| W2/W3 | `web/css/app.css:484-511` | dialog / toast 进入 | 160 / 180 ms | 全局 1 ms |
| W4 | `web/js/ui.js:211-215` | toast 退出 | 160 ms 字面量 | 1 ms |
| W5 | `web/css/app.css:453-454` | skeleton shimmer | 1.4 s **infinite** | 1 ms 但**仍 infinite** |

| ID | 级别 | 位置 | 证据与影响 | 建议 |
|---|---|---|---|---|
| M1 | **P1** | `app/Services/MotionSettings.cs:11,28-29,31-37`；`MainWindowViewModel.cs:183-185,217-222`；`engram/settings.py:41` | `Enabled=Detect()` 先按 Windows SPI 0x1042 初始化，但启动时 `ApplySavedMotionAsync` 一定执行；`Apply` 把除 `"reduced"` 外的一切（含 `"full"`、null）映射为 enabled。默认设置就是 `"full"`，所以**全新配置下 Windows"显示动画"关闭也会播放动画**；DESIGN.md §8 写的是两者都生效。✔ | `Enabled = Detect() && motion != "reduced"`；启动、设置页、设置加载统一走同一套 AND 语义。Effort S。 |
| M2 | P2 | `app/Styles/Tokens.axaml:512-522` vs `:524-529`；`MotionTests.cs:280-282` | `BrushTransition(Background)` 挂在 `ListBoxItem` 上，但 hover/selected 的 Background setter 在 `/template/ ContentPresenter` 上；Transition 只观察自身控件的属性，所以悬停是瞬变，120 ms 从不运行。测试只断言 transition 对象存在，因此在坏实现上照样绿。✔（结构与语义已核对） | 把 setter 移到 `ListBoxItem /template/ ContentPresenter`（或在 ContentPresenter 上加 transition）；测试改为断言实际颜色插值。Effort S。 |
| M3 | P2 | `engram/web/css/app.css:453-454,596-598` | 媒体查询只把 `animation-duration` 改成 1 ms `!important`，`iteration-count` 仍是 infinite → 1 ms 高频循环 + 持续重绘，比不动更糟；shimmer 1.4 s 与 toast 180 ms 是硬编码，未用 `--dur`。✔ | 媒体查询内 `animation: none`；时长改为 token。Effort S。 |
| M4 | P2 | `engram/web/js/app.js:96,106-111` | 视图渲染（含 fetch）在 `startViewTransition` 的更新回调内 await，新快照要等数据到齐才截取，交叉淡化在数据到达**之后**再播 ~250 ms（超过 200 ms 契约），且没有 `::view-transition` 规则覆盖 UA 时钟。 | 加 `::view-transition-group(root){animation-duration:120ms}`；先渲染 skeleton 再换内容。Effort S/M。 |
| M5 | P2 | `MainWindow.axaml.cs:276-303`；`SettingsView.axaml:137` | "减少动效"只处理未来 ListBoxItem（`ApplyReducedStyles`），不取消 PageHost / PalettePanel / TraceMap 正在进行的过渡与 mid-fade 透明度；文案却说"切换立即生效"。 | Changed 时对三处直接清 Transitions 并置 Opacity=1。Effort M。 |
| M6 | P2 | `MainWindow.axaml.cs:97-101,110-147` | 关闭面板一律 `FocusPage()`，焦点落到页面默认控件而非唤起前元素；且焦点在 180 ms 淡出仍在绘制时就已移动。 | 打开前保存 `FocusManager.GetFocusedElement()`，关闭时恢复。Effort S。 |
| M7 | P2 | `app/Controls/TraceMap.cs:50-55`；`MemoryViewModel.cs:74-75,505-552`；`MemoryTests.cs:218-221` | 只监听 `NodesProperty.Changed`，而真实数据是同一个 `ObservableCollection` 原地 Clear/Add（不触发属性变更），所以 180 ms 淡入在真实数据上几乎不播；同 id 重载 `DetailId` 相等时连可见性都不翻转 → 图谱可能陈旧。测试用"赋新数组"绕开了这个问题。 | 订阅 `CollectionChanged` → `InvalidateVisual` + 在 `HasTraceMap` 变 true 时启动淡入。Effort M。 |
| M8 | P2 | `app/App.axaml:9-13`；`Tokens.axaml`（无 ControlTheme 覆盖） | ToggleSwitch 拇指、Flyout/Popup、ScrollBar、ProgressBar 等 FluentAvalonia 动画完全不受 MotionPlan/MotionSettings 影响；Avalonia 没有全局动画开关。没有测试覆盖。 | 枚举实际使用的库控件，逐一加 reduced 时 `Transitions=null` 的 style；在文档里写清覆盖范围。Effort L（审计）/ 每控件 S。 |
| M9 | P2 | `MotionPlan.cs:14,22`；`Tokens.axaml:520`；`MainWindow.axaml.cs:190,199,231,244,270`；`TraceMap.cs:96` | "单一真源"只对了一半：120 ms 在 XAML 里重复一份；缓动根本不在 plan 里（`new CubicEaseOut()` 复制 5 次）；20 ms 关闭宽限内联；`MotionPlan.HoverBrush` 是**死字段**（全仓只出现在 `MotionPlan.cs:14` 与 `MotionTests.cs:56,72`，无视图读取）。 | 把 Easing、CloseGrace 放进 plan；删/改 HoverBrush；加 XAML↔plan 奇偶测试。Effort M。 |
| M10 | P3 | `MainWindow.axaml.cs:202-208,273`；`TraceMap.cs:99` | 无守卫的 dispatcher Post：打开面板的 Post 若在关闭之后执行，会把 Opacity 拉回 1 → 幽灵遮罩（hit-test 已关，画面还在）。 | 每次过渡带 generation token，状态变了就放弃。Effort S。 |
| M11 | P3 | `TraceMap.cs:115-155`；PageHost 淡入 | Render 每个节点每帧 new Pen/DashStyle/Typeface/FormattedText；页面淡入每帧重绘整棵子树，无快照缓存。集显/VM/4K 有掉帧风险。 | 缓存画笔/字体/排版；淡入期间用 RenderTargetBitmap 快照。Effort M。 |
| M12 | P3 | `MotionTests.cs:23-24,280-282,321` | 只断言 120–200 ms 区间，不断言精确值；无缓动、无 XAML 奇偶、无焦点恢复、无快速开关、无 OS/env 矩阵；`PageFadePassesThroughAMidpoint` 用 120 ms 窗口 + 20 ms sleep，天然易抖。`PaletteClose…` 的 0.64 已定位：`PumpUntil`（`:31-42`）每 20 ms 才 `ForceRenderTimerTick()` 一次，墙钟 180 ms 时 160 ms 过渡只推进 ≈29%，断言取到 `CubicEaseOut(0.29)=1−(1−0.29)³≈0.64`；同时生产代码 `Transitions=null; Opacity=1` 并不取消已启动动画，需下一帧本地值才生效（真实但窄的假设）。 | 精确值表 + 奇偶/焦点/快速开关用例；时间敏感断言改 `PumpUntil`；隐藏改由过渡 `Completed` 驱动。Effort M。 |
| M13 | P3 | `web/css/tokens.css:37-38`；`ui.js:212-214` | 只有一个 `--dur:160ms` 且只用了一次（dialog）；toast 进入 180 ms、退出 160 ms、移除 180 ms 都是字面量；`ease` 也是字面量；视图过渡完全未 token 化。 | `--dur-fast/base/slow`（120/160/180）并统一映射。Effort S。 |
| M14 | P3 | `SettingsView.axaml:133-138` | 设置页不说明"完整"会覆盖系统减少动画（M1），也不说明进行中的过渡不会被切断（M5）；页面淡入固定在内容加载前开始，慢 Core 下等于给空视图做动画、随后内容突现。 | 改文案；把淡入移到内容就绪后，或只淡外壳。Effort S。 |
| M15 | P2 | `SettingsViewModel.cs:182,187-197`；`MainWindow.axaml.cs:110-146` | 设置页选中"减少"会立即 `MotionSettings.Apply` 预览，但**没有 Discard/离开回滚**（全 VM 无 Discard 命令）：不保存就导航离开，应用保持 reduced 而 `settings.json` 仍是 full，下次启动/重载才被纠正。 | 预览用瞬时覆盖；离开或未保存时恢复 `_loaded.Appearance.Motion`。Effort S。 |

### 3.4 Web 控制台

| ID | 级别 | 位置 | 证据与影响 | 建议 |
|---|---|---|---|---|
| W1 | P2 | `app.js:282-284,131-135,283`；门禁点 `persona.js:67,99,117,185,337,413,551`、`sleep.js:198,226,303,351`、`memory.js:377` | `refreshStatus()` 未 await 就 `route()`；`state.readOnly` 要等 `/api/overview` 返回才确定，失败时 catch 静默、保持 undefined，20 s 轮询也不会重渲染已挂载视图。`--read-only` 会话首帧可能短暂显示可点的保存/启用/通过/应用，overview 失败则永久可点（点了 403）。 | 先 await 状态再渲染；未知期间默认只读；状态变化时重渲染。Effort S。 |
| W2 | P2 | `ui.js:276-303`；`memory.js:128-188` | 可点击行只挂 `onclick`，无 tabindex/role/keydown；`tr` 带 `aria-selected` 却没有 row/grid 角色 → memory 选择纯鼠标。 | 行加 `tabindex=0` + Enter/Space。Effort M。 |
| W3 | P2 | `app.js:69-119`；`index.html:14-29,37` | 路由换视图后不移动焦点；无 skip link；`aria-live="polite"` 会播报，但键盘用户每次导航要重 Tab 7 个链接。 | `h1.focus()`（tabindex=-1）+ 跳转链接。Effort S。 |
| W4 | P2 | `tokens.css` `--faint #6b7484`；`app.css:569` | `--faint` 在 bg 上 3.88:1、panel 上 3.50:1，11–12px 元信息低于 AA 4.5:1；`--bad #d8574f` 4.24:1 临界；`--dim/--text/--accent` 通过。 | `--faint` 提到 ~`#7c8697`。Effort S。 |
| W5 | P2 | `app.js:172-181,266` vs `index.html:23`、`app.js:15-18` | "接入"（hosts）在导航与标题里存在，但命令面板 COMMANDS 与 `g` 快捷键映射都缺它。 | 补一条 COMMANDS + `g h`。Effort S。 |
| W6 | P3 | `serve.py:1061-1063` | 访问日志过滤取 `args[0]`（请求行）判断 4xx/5xx，而 `log_request` 传的是状态码在第二个参数 → 客户端错误从不落日志。 | 改判 `args[1]`。Effort S。 |
| W7 | P3 | `persona.js:317-326`；`sleep.js:351-358` | persona 创建 POST 期间不禁用按钮就导航，双击可建两个 draft；proposal 批量通过/拒绝只在只读时禁用，不在提交中禁用（memory/apply 路径是对的）。 | 加 in-flight guard。Effort S。 |
| W8 | P3 | `app.js:283`；`persona.js:371-378` | 20 s 状态轮询不清除、不随 visibilitychange 暂停；persona 预览防抖在离开视图后仍会触发并向已卸载的节点写 DOM。 | 视图 teardown / 可见性切换时清理。Effort S。 |
| W9 | P3 | `recall.js:39-41,118-154`；`persona.js:258-267,370`；`app.css:463,488,524`；`ui.js:206-216` | 内联样式字符串、`gap:12px`、`max-height:220px`、`calc` 宽度、toast 160 ms 绕过 token。 | 收进 tokens。Effort M。 |
| W10 | P3 | `serve.py:1249-1261` | `EngramError` 原文返回；sqlite 503 在 `"none"` 路由带原始异常（绝对 DB 路径）。泄露有界但真实。 | 去掉路径，只给类别。Effort S。 |
| W11 | P3 | `persona.js:373,552`；`serve.py:970` | 只读下禁用实时预览，但 `POST /api/persona/preview` 是 `"none"` 且不写库；publish 的 plan/verify 仍可点、只有 apply 禁用。 | 门禁与路由实际能力对齐。Effort S。 |

Web 其它核对：0 innerHTML/outerHTML/insertAdjacentHTML sink；`ui.js:42-45` 结构化转义；静态目录穿越被 `serve.py:1084-1092` 拦；Host 白名单 `:1157-1166`；Origin 白名单 `:1177-1186`；token 注入只进 `index.html` 且 `html.escape(quote=True)`；CSP + no-referrer；无 cookie → 无经典 CSRF；HEAD 未实现（405）、无 CORS 预检（防御性，但 `curl -I` 会失败）。

---

## 4. 文档/既有结论对账

| 既有声明 | 出处 | 实测/复核 |
|---|---|---|
| "421/425/427 tests" | HANDOFF.md（2026-10-21 轮次日志）、docs/beta-checklist.md:13、docs/audit-reconciliation-2026-10-22.md:23 | 基线 **475**（+ p3b 76），M2 后 **529**。三个旧数字互相矛盾且过期；2026-10-22 已同步为首屏 529 / 基线 475，日志里的旧数字保留为历史并加标注。 |
| "adapter hook 9/9" | 多份文档 | **17/17**（基线 15/15；M1-02 新增 2 条）。已同步。 |
| "桌面 headless 36/36" | HANDOFF.md:1202,1220,1236,1258；docs/beta-checklist.md:27 | 基线 **46**（含 8 条 MotionTests）；M0-01 修竞态、M2-10 新增 4 条后 **58/58**。beta-checklist:27 与 HANDOFF 首屏已同步，日志中的 36/36 标注为历史。 |
| "37 条路由 / 六视图" | ROADMAP.md:47；README.md:103 | **40 路由 / 7 视图**（none 20 / token 3 / write 17，`len(ROUTES)` 实测）。README/ROADMAP 本轮已同步为 40 路由 / 7 视图。 |
| "19 views"（本轮子代理口径） | 子代理报告，非文档原文 | **口径错误**：文档写的是"六视图"，"19"是旧 headless 测试数（DESIGN.md:151）。以本文件 40 路由 / 7 视图为准。 |
| reconciliation 的行号引用（如 serve.py:885-963） | docs/audit-reconciliation-2026-10-22.md | 已漂移：路由表现在 926-1004，鉴权 1150-1190；该文档"验证"列原为"待填"，2026-10-22 已改为"见 full-audit 状态列"（本文 §7）。 |
| "Web 无动效 / 无 reduced-motion" | 旧审计稿 | **假**：5 处动效源（shimmer/dialog/toast 进出/ViewTransition），且有部分 `prefers-reduced-motion`（app.css:596-598）。 |
| "HoverBrush 被当成 Thickness 用" | 旧审计稿 | **树里不存在**：`HoverBrush` 只在 `MotionPlan.cs:14` 与测试里出现，工作树无 Thickness 绑定；真正的 hover 缺陷是 M2/M9。 |
| "GET /api/recall 会在 `--read-only` 下写 access_log" | 本轮子代理初报（后自称 confirmed） | **误报，已否证**：`recall.record()` 只被 `engram/cli.py:516` 与 `engram/mcp_server.py:161` 调用；`serve.py:ep_recall`（:510-524）只调 `recall.recall()`，后者不写库（`persona.resolve` 不记日志，`_log_voice_overrides` 只在 `snapshot()` 里）。**不要**按这个方向改代码。 |
| "forget --purge 永久删除" | forget.py:99/102 文案 | 部分不成立：FTS 正文残留（C2）；episode 保留有说明，但 FTS 没说明。 |

### 4.1 对前序审计的更正（2026-10-22 复核对账）

> 只更正「早前结论与当前事实不符」的地方，不涉及任何修复状态（见 §7）。

| # | 早前说法 | 复核事实 | 证据 |
|---|---|---|---|
| 4.1-a | 前序对账/子代理初报把 `GET /api/recall` 记为「只读模式下仍写 `access_log`」的 P1（当时自称已 confirmed） | **不成立**。`recall.record()` 是唯一的写入记账入口，只被 CLI 与 MCP 调用；HTTP 的 `ep_recall` 只调 `recall.recall()`，后者不写库。按这个方向改代码会改错 | `engram/cli.py:516`、`engram/mcp_server.py:161`（全仓仅这两处调用）；`engram/serve.py:510-524`（`ep_recall` 只调 `recall()`） |
| 4.1-b | 控制台「发布」面板视为覆盖全部宿主（既有 Web 审计未提） | **只列 3 个**：发布面板宿主下拉硬编码 `SUPPORTED_HOSTS = ["dsh","claude-code","codex"]`，而 `model.HOSTS` 有 7 个；建人格路径反而用服务端下发的 `data.hosts`，两条路径不一致 | `engram/web/views/persona.js:12`（常量定义）、`:487`（发布面板 `SUPPORTED_HOSTS.map` 生成 option）、`:296`（建人格用 `data.hosts`） |
| 4.1-c | 路由/视图数：文档写 37 路由 / 六视图；子代理一度报 "19 views" | **40 路由 / 7 视图**（"19" 是旧 headless 用例数，非视图数） | `from engram.serve import ROUTES` → `len==40`（none 20 / token 3 / write 17）；`engram/web/views/` → overview/memory/recall/sleep/persona/hosts/flow 共 7，导航 7 项 |
| 4.1-d | headless「36/36」；本轮初测「45/46，套件是红的」 | 套件实际 46 条（基线）；唯一失败是**测试时钟 flake**：`PumpUntil` 每 20 ms 才推一次渲染时钟，160 ms 过渡在墙钟 180 ms 时只推进 ≈29%（故取到 `CubicEaseOut(0.29)≈0.64`），叠加 **headless 下 `DispatcherTimer` 不随墙钟推进**。M0-01 改为 `Task.Delay` + `PumpUntil` 后稳定，M2 后 **58/58** | `app/Engram.App.Tests/MotionTests.cs`、`app/Views/MainWindow.axaml.cs`（palette 关闭路径） |
| 4.1-e | 控制台 memory 详情依赖的「1 跳邻居」迷你图 | **函数不存在**：`memory.js` 调 `miniGraph(...)`，全仓库无定义，任何有 1 跳邻居的节点详情会抛 `ReferenceError` 并显示错误面板（既有 web 审计与静态契约测试均未覆盖） | M2 收尾时移除该区块（入边/出边列表已完整覆盖邻居），`node --check` 与 21 条 web 契约测试通过 |

---

## 5. 建议约定的优化清单

> 原则：先修"契约不一致 + 红灯"，再修结构性性能，最后做需要设计决策的动效/可访问性/工程化。每项都给出可验收的边界。

### A. 立即做（小改动、高确定性，建议本轮一起清）

| # | 项 | 对应对照 | 验收 |
|---|---|---|---|
| A1 | 桌面 sidecar 健康检测 + 断线提示 + 重连 | D1 | 杀掉 serve 后 5 s 内侧栏变"已断开"，重连按钮可用 |
| A2 | 桌面只读语义统一：启动传 `--read-only`，或改文案 | D2 | `advanced.read_only=true` 下保存/发布被 Core 拒绝；或设置页不再声称"Core 只读" |
| A3 | purge 同事务清 `node_fts`；episode 保留写进文档 | C2 | purge 后 `SELECT count(*) FROM node_fts WHERE node_id=?` = 0；DESIGN/CLI 文案一致 |
| A4 | 动效语义改为 `Detect() && motion != "reduced"` | M1 | `ENGRAM_REDUCED_MOTION=1` 或 Windows 关闭动画时，默认 `full` 下也无过渡 |
| A5 | hover transition 改挂 ContentPresenter；测试断言真实插值 | M2 | 悬停背景在 120 ms 内连续变化；测试在旧实现上会红 |
| A6 | Web reduced-motion 用 `animation:none` 处理 shimmer | M3 | `prefers-reduced-motion` 下 skeleton 静态无重绘 |
| A7 | 修 `PaletteCloseKeepsHostVisibleThenHides` 的竞态断言 | 已修（M0-01，见 §4.1-d） | M2 后套件 58/58；连续多次稳定 |
| A8 | 文档对账：测试数、视图/路由数、占位符、reconciliation 行号 | 第 4 节 | HANDOFF/beta-checklist/audit-reconciliation 不再自相矛盾 |
| A9 | 修并发重连：`SemaphoreSlim` + generation，只释放自己启动的 sidecar | D17 | 快速连点"重试"两次，进程数始终 1，健康实例不被误杀 |

### B. 本轮/下一轮（结构性，中等改动）

| # | 项 | 对照 | 备注 |
|---|---|---|---|
| B1 | recall 证据延后到 top-N + 批量 `get_node`；补 benchmark 脚本 | C1 | 用大图 fixture 对比查询数与 p95 |
| B2 | capture 改增量写入，episode 不再每轮全量重写 | C6 | 20 s hook 预算内完成；磁盘增长线性 |
| B3 | `Store` 连接缓存 + `user_version` 快路径；迁移事务化 | C5/C7 | 每请求 DDL 归零；双进程首启不崩 |
| B4 | publish 审计 best-effort；install 写后失败可回滚 | C4/C8 | 注入 busy/lock 模拟 |
| B5 | capture 会话并发改 upsert | C9 | 两会话并发不再 IntegrityError |
| B6 | persona 编辑保存降级 draft（或拒绝非 draft） | C3 | 保存后状态=draft，激活需显式动作 |
| B7 | Web 首帧只读状态：await + 默认只读 + 状态变化重渲染 | W1 | `--read-only` 下首帧无写按钮 |
| B8 | Web 键盘可达：行 tabindex/Enter、焦点到 h1、skip link | W2/W3 | 全键盘可完成一次 memory 选择 + 导航 |
| B9 | Palette 键盘闭环：Tab 循环 + 打开时禁用 PageHost + 焦点恢复 | D4/M6 | Esc 后焦点回到唤起控件；Tab 不逃逸到遮罩后 |
| B10 | Memory 大数据：HashSet 去重、批量替换、ScrollIntoView、detail 请求取消 | D7 | 1 万行加载不卡顿、选中可见；j/k 连按只保留最后一次详情 |
| B11 | TraceMap 订阅 CollectionChanged；真实集合上淡入 | M7 | 同 id 重载图谱也刷新 |
| B12 | 动效单一真源：Easing/CloseGrace 入 plan、删 HoverBrush、XAML 奇偶测试 | M9 | plan 与 XAML/CSS 数值不一致时测试红 |
| B13 | Web 动效 token 化 + `::view-transition` 120 ms | M4/M13 | 不再有 250 ms/字面量时长 |
| B14 | 隧道键放行按钮：共享 `IsTextInput/Button` guard | D16 | 焦点在按钮上时 Space/Enter 只激活按钮 |
| B15 | 剪贴板与异步 void 安全包装 | D11 | 剪贴板异常只报状态、不崩进程 |
| B16 | 设置页动效预览回滚 | M15 | 不保存离开后动画状态与 `settings.json` 一致 |

### C. 后续（需要设计决策或更大投入）

| # | 项 | 对照 | 为什么放后面 |
|---|---|---|---|
| C1 | FluentAvalonia 控件 reduced-motion 覆盖审计 | M8 | **已修 (WP2)**：`ReducedControlStyles()` 覆盖 9 类控件 |
| C2 | 淡入渲染缓存（页面快照、TraceMap 画笔缓存）+ 低端机 profile | M11 | 需要实机/VM 数据，收益依赖硬件 |
| C3 | 动效规格生成：一份 JSON → C# plan + XAML + CSS | M9/M13 | 工程化投入大，B12 先止血 |
| C4 | Web 路由改造：先 skeleton 后交叉淡入 | M4 | 涉及视图生命周期，风险高于收益 |
| C5 | compiled bindings + 绑定错误测试门禁 | D9 | 要逐视图补 `x:DataType`，改动面大 |
| C6 | 单实例守卫 / 本地进程模型 | D15 | **已修 (WP2)**：单实例 Mutex + 第二实例原生提示 |
| C7 | benchmark harness（recall/capture/publish p95） | C1/C6 | **已修 (WP2)**：`engram bench` 输出 publish/capture p50/p95 |
| C8 | 日志隐私：token 不落盘、query 脱敏 | D8 | **已修 (WP2)**：握手 token 掩码、4xx/5xx query 脱敏 |
| C9 | 文案 honesty 全量核对（只读/动效/删除） | D2/M14/C2 | **已修 (WP2)**：purge help、动效说明、Web 删除确认 |
| C10 | 清理 4 个未跟踪的 `.probe*.py` 遗留探针 | — | 需你确认它们不是正在用的脚本 |
| C11 | 主题令牌化：区分 hover/selected、Light/高对比草稿 | D20 | **hover/selected 已修 (WP2)**；Light/高对比仍未做 |

---

## 6. 已确认的约定（2026-10-22）

1. **本轮只出报告，不改代码。** A1–A9 留待后续排期；报告定位为后续改动的依据。
2. **B 组暂不排。** 结构性优化（B1–B16）等 A 组落地后再评估优先级。
3. **动效语义采用"系统 ∧ 应用"**：任一说减少就减少（`Enabled = Detect() && motion != "reduced"`），符合 DESIGN.md §8；对应 A4/M1，M1-12 已实现。
4. C7 已随 WP2 落地；`.probe*.py` 已在公开发布清理时移除。

确认后我再按批次改代码；本轮所有结论以本文件为准。

---

## 7. 修复排期状态（2026-10-22，M1/M2/WP2 已修）

> 计划来源：Lead 2026-10-22 修复排期，分 M1 / M2 两批。
> **M1 已于 2026-10-22 落地**（commit 见仓库历史）：python 494 OK、hook 17/17、
> `dotnet build` 0 warning / 0 error、headless 54/54 连跑 3 次、40 路由 / 7 视图。
> M2 行仍为待修。证据一律来自本报告正文，或标注「本轮补核」的当次实测。

### 7.1 M1 批（先修，`已修 (M1)`）

| 计划项 | 状态 | 对应审计编号 | 证据 |
|---|---|---|---|
| M1-02 adapter argv / timeout / capture 队列 | 已修 (M1) | C11、C9 | `adapters/dsh/index.js:43,124,130`（recall 1500 ms、超时统一报 timeout、`child.kill()` 只杀直接子进程）；`engram/capture.py:694-720`（按 session 的写入无锁） |
| M1-03 影子库守卫 | 已修 (M1) | 报告未单列（最接近 D15） | `engram/cli.py:1807-1819` 非豁免命令在缺库时退出 2 并提示 `engram init`，不再 mkdir 建空库；`mcp` 作为引导路径豁免（`tests/test_cli.py` 覆盖） |
| M1-04 effective read_only + settings 合并 | 已修 (M1) | D2、C10 | 修复为服务端实时判定：`engram/serve.py:128-168` 按 settings.json mtime 缓存，`effective_read_only` = CLI 旗标 ∨ `advanced.read_only`，写路由 403、`POST /api/settings` 豁免；`engram/settings.py:156-200` deep-merge；设置页文案同步 |
| M1-05 并发初始化 | 已修 (M1) | C7 | `app/ViewModels/MainWindowViewModel.cs:160-201`（无单飞门闩）；修复后 `SemaphoreSlim(1,1)` + `WaitAsync(0)`，测试 `ConcurrentInitializeCallsStartTheSidecarOnce` |
| M1-06 Core 存活探测 | 已修 (M1) | D1 | `app/Services/CoreProcess.cs`（全文无 `Exited` 订阅，仅 `:202-210` Dispose）；`app/ViewModels/MainWindowViewModel.cs:186-187,199` |
| M1-07 Web 只读 fail-open | 已修 (M1) | W1 | `engram/web/js/app.js:282-284,131-135`；门禁点 `persona.js:67,99,117,185,337,413,551`、`sleep.js:198,226,303,351`、`memory.js:377` |
| M1-08 发布宿主覆盖 | 已修 (M1) | §4.1-b（本轮补核） | `engram/web/views/persona.js:12`（`SUPPORTED_HOSTS` 3 个）、`:487`（发布面板下拉）；对照 `model.HOSTS` 7 个 |
| M1-09 双击重复提交 | 已修 (M1) | W7 | `persona.js:317-326`（创建 POST 期间不禁用即导航）；`sleep.js:351-358`（批量通过/拒绝不在提交中禁用） |
| M1-10 点击劫持响应头 | 已修 (M1) | 报告未列（本轮补核） | `engram/serve.py:1069-1074`、`:1109-1114` 只有 `nosniff`/`no-store`，无 `X-Frame-Options`；`engram/web/index.html:7` 的 CSP 是 meta 形式且只有 `frame-src`，无 `frame-ancestors`（meta CSP 也不支持该指令）→ 可被任意站点 iframe 套壳 |
| M1-11 焦点 / 表格行可达 | 已修 (M1) | W2 + D4/M6 | `engram/web/js/ui.js:276-303`、`memory.js:128-188`（行无 tabindex/role/keydown）；`app/Views/MainWindow.axaml.cs:97-101,110-147`（关闭后 `FocusPage()` 不还原） |
| M1-12 动效 AND 语义 | 已修 (M1) | M1 | `app/Services/MotionSettings.cs:11,28-29,31-37`；`app/ViewModels/MainWindowViewModel.cs:183-185,217-222`；`engram/settings.py:41`（默认 `full`） |
| M1-13 hover transition 目标 | 已修 (M1) | M2 | `app/Styles/Tokens.axaml:512-522`（transition 挂 `ListBoxItem`）vs `:524-529`（setter 在 `/template/ ContentPresenter`） |
| M1-14 reduced motion CSS | 已修 (M1) | M3 | `engram/web/css/app.css:453-454,596-598`（`animation-duration:1ms` 但 `iteration-count` 仍 infinite） |

### 7.2 M2 批（随后，`已修 (M2)`）

| 计划项 | 状态 | 对应审计编号 | 证据 |
|---|---|---|---|
| schema 快路径 | 已修 (M2) | C5 | `engram/db.py:206-260`：先读 `PRAGMA user_version`，==4 直接返回（二次打开零 DDL）；迁移在 `BEGIN IMMEDIATE` 内完成并落版本；高于 v4 在任何 DDL 前拒绝。`tests/test_store_m2.py` 8 条 |
| 事务深度 | 已修 (M2) | 本轮补核 | `engram/store.py:216-245`：先 COMMIT/RELEASE，成功后才递减深度；失败 ROLLBACK 且深度归零（`tests/test_store_m2.py` 注入失败） |
| recall 证据批量化 | 已修 (M2) | C1 | `engram/recall.py:108-145` 先排序/截断/预算裁剪，再 `Store.list_evidence_bulk`（`engram/store.py:548`）一次 `IN` 查询；items/evidence/dropped JSON 形状不变；`tests/test_recall.py` 4 条 |
| 短查询引号/LIKE 路径 | 已修 (M2) | C13 | `engram/store.py:143-175` 统一 `normalize_query`（去引号/前导操作符/纯标点、去重、小写），`find`/`candidate_ids` 共用；无 FTS 词元时回退 LIKE；`tests/test_search.py` 7 条 |
| persona 版本 / 事务 / draft→active | 已修 (M2) | C3、C15 | `engram/persona.py:446-...` 版本分配移入 `store.tx()`，`IntegrityError` 重试 3 次；`POST /api/persona` 返回真实 `status=draft` 并提示「已保存为草稿」；`publish.plan` 拒绝非 active 并给中文错误；版本竞争/草稿/发布前置均有测试 |
| publish 失败恢复 | 已修 (M2) | C4 | `engram/publish.py:361-430`：写后哈希不匹配时恢复原始字节（新建文件则删除）再抛错；`access_log` 移出 `PublishLock` 且 best-effort；`tests/test_publish_lifecycle.py` 4 条 |
| purge 清 FTS | 已修 (M2) | C2 | `engram/forget.py:93` 调 `Store.unindex`（`engram/store.py:895`）与 DELETE 同事务；文案改为「节点/证据/边/检索索引删除，episode 文件保留」；测试断言 FTS 不再命中 |
| HTTP 边界 | 已修 (M2) | W10 + §3.4 尾注 | `engram/serve.py:1253` 拒绝空 Host（403）；`:1172` Content-Length 非法 400 / 超限 413；`:1200` 405 前 drain；503 返回「数据库忙」不含路径；`tests/test_serve.py` 9 条 |
| memory 重取 | 已修 (M2) | D7、D5 | 桌面：`MemoryViewModel`/`RecallViewModel` 每请求 CTS + seq，旧响应丢弃（`app/Engram.App.Tests/M2DesktopResidualsTests.cs`）；Web：视图保持挂载、仅切选中不重取、`listSeq/detailSeq/facetsSeq` 代际守卫、滚动位置保留（`engram/web/views/memory.js`） |
| EpisodeReader 陈旧写回 | 已修 (M2) | D18 | `app/ViewModels/EpisodeReaderViewModel.cs`：`Close()` 取消并 `_seq++`，重连 `Attach` 清旧内容并提示重载；失败/空响应不再保留旧原文；headless 覆盖 |
| 剪贴板 async void | 已修 (M2) | D11 | 8 个剪贴板 handler + trace 点击改为 guarded Task（`app/Views/GuardedAsync.cs`），异常显示「复制失败：…」；`app/` 已无 `async void` |
| Palette 模态性 | 已修 (M2) | D4、M6 | `app/Views/MainWindow.axaml.cs:168-176` 打开时 `ShellContent.IsHitTestVisible=false`、关闭恢复；`PalettePanel` `TabNavigation=Cycle`；Esc/焦点恢复保留；headless 覆盖 |
| web 列表/刷新交互（M2-09） | 已修 (M2) | D7、D5 + 子代理复核 | `engram/web/js/app.js` 视图挂载 + `parseHash` 容错回退 + 20s 轮询在 pagehide 停止；`hosts.js` 渲染前清空；`overview.js` 刷新真实重绘；契约测试 21 条 |
| memory 迷你图（审计外） | 已修 (M2) | 4.1-e | 移除引用不存在 `miniGraph` 的「1 跳邻居」区块（入/出边列表已覆盖），`node --check` 通过 |

### 7.3 与 A/B/C 清单的关系

- §5 的 A1–A9 / B1–B16 / C1–C11 是**修复方向**清单；本节是它的**排期映射**，编号不同不可互换引用。
- 状态：`已修 (M1)` 13 项、`已修 (M2)` 14 项、`已修 (WP2)` 6 项，均带证据与测试；A/B/C 中尚未排期的项见 §5。
- 最终基线（2026-10-22 M2 + WP2 后实测）：Python **532**、hook **17/17**、headless **61/61**、p3b **76**、路由 **40**、视图 **7**。

### 7.4 WP2 批（收口 C 组，`已修 (WP2)`）

| 计划项 | 状态 | 对应审计编号 | 证据 |
|---|---|---|---|
| 日志隐私 | 已修 (WP2) | C8、D8、W6 | `engram/serve.py:1119-1130` 只记 4xx/5xx，`_status_code` 取真实状态（旧代码取 `args[0]` 请求行所以 4xx 从不落日志），`_redact_query` 去掉查询串；`app/Services/CoreProcess.cs:144` 握手日志改用 `RedactHandshake` 掩码 token。测试：`tests/test_serve.py::RequestLogPrivacyTests` 3 条、`app/Engram.App.Tests/Wp2SafetyTests.cs` 3 条 |
| 单实例守卫 | 已修 (WP2) | C6、D15 | `app/Services/SingleInstanceGate.cs`（`Local\Engram.App.SingleInstance` Mutex）、`app/Program.cs` 第二实例写日志并弹原生提示后退出、`NativeMessageBox.cs`；这样不会出现两个 sidecar 争同一 home/DB。测试：`SecondInstanceGateIsRefused` |
| Fluent 控件 reduced-motion | 已修 (WP2) | C1、M8 | `app/Views/MainWindow.axaml.cs` 的 `ReducedControlStyles()` 在减少动效时对 Button/ToggleButton/ToggleSwitch/CheckBox/RadioButton/ComboBox/TextBox/MenuItem/TabItem 置空 `Transitions`，关闭时移除恢复主题值；headless 61/61 |
| hover/selected 令牌区分 | 已修 (WP2) | C11、D20 | `app/Styles/Tokens.axaml:15-17`：`Selected` 由与 `Hover` 相同的 `#171C1F` 改为 `#232B2F`、`SelectedStrong` 改为 `#2C363A`；列表 `:selected` / `:selected:pointerover` 仍用 Selected |
| benchmark harness | 已修 (WP2) | C7、C1 benchmark | `engram/cli.py:cmd_bench` 新增 `publish_p50/p95_ms`、`capture_p50/p95_ms`（8 次真实 publish plan+apply、8 个合成 session capture）；实测 200 节点：publish p95 22.6 ms、capture p95 12.3 ms，JSON/文本输出均含新字段 |
| 文案 honesty | 已修 (WP2) | C9 | `engram/cli.py` 的 `forget --purge` help 改为「永久删除节点、证据与索引（需 --yes；episode 原文保留）」；`app/Views/SettingsView.axaml:138` 动效说明补「控件过渡」；Web 彻底删除确认文案原本已注明 episode 保留 |
