# 桌面端 UI/UX 审计与第一轮改造记录

审计对象：`app/`（Avalonia 12.1.4 + .NET 10），基线提交
`2145216 baseline: desktop shell before UI/UX iteration 1`。
参考：`DESIGN.md`、`engram/web/`、`engram/serve.py` 的实际接口。
本轮未修改 `engram/` 下的 Core 代码。

> 2026-10-22 的整体对账（PLAN/ROADMAP/README/DESIGN vs 实现与真实数据）见
> [`audit-reconciliation-2026-10-22.md`](audit-reconciliation-2026-10-22.md)；
> 本文只保留桌面 UI 的细节、证据与改造记录。

## 1. 基线问题

| 区域 | 问题 | 证据 |
|---|---|---|
| 字号/对比度 | 多处 10px + `TextFaint` 承载正文/说明；Windows 100% DPI 下可读性不足 | `app/Views/SettingsView.axaml` 旧版、`PlaceholderView.axaml` |
| 设置 | 每次 PropertyChanged 防抖自动保存；保存 payload 用 `PublishSettings(null)` / `AdvancedSettings(false)` 重建，会清空 `publish.default_target` | 旧 `SettingsViewModel.QueueSave/SaveAsync` |
| 设置 | 主题/密度是可选下拉，但桌面版实际不会切换；属于假控件 | 旧 `Themes/Densities` |
| 页面 | 召回、睡眠只有占位；人格/接入是「Core 接口已就绪」的假承诺 | 旧 `MainWindowViewModel` 占位构造 |
| 证据链 | 记忆详情有引文和「查看原文」，但原文阅读是 modal/网页式，缺少真实行号、截断提示和命中上下文 | 旧 `MemoryView` |
| 状态 | 空态、加载、错误不完整；部分列表无行内错误，Core 断开时页面仍显示「正在读取记忆库…」 | 旧 `OverviewView` / `SettingsView` |
| 生命周期 | sidecar 的 stdout/stderr 只读握手行，管道填满后 Python 会阻塞；App 退出不保证杀进程树 | `CoreProcess` 旧版 |
| 数据写入 | `HttpClient.PostAsJsonAsync` 可能使用 chunked 编码，本地 serve 只认 `Content-Length`，返回 400「缺少参数 approve」 | 实测 settings/decide 均复现 |
| 无障碍 | 导航按钮的 automation name 是 `Avalonia.Controls.Grid`；命令面板名称不明确 | UI Automation 树 |

## 2. 本轮改造

### 2.1 基座与 token

- 引入 **FluentAvaloniaUI 3.1.0** 与 **FluentIcons.Avalonia.Fluent 2.1.344**（MIT），
  移除 `Avalonia.Themes.Fluent`；`App.axaml` 使用 `FluentAvaloniaTheme`，
  `CustomAccentColor="#5B9CF8"`。
- `app/Styles/Tokens.axaml` 重写为产品 token + 控件样式：深色 `#12151C` 底、
  `#1A1F2A` 面板、`#2B3342` 分隔、`#D6DBE5` 正文、`#8B95A6` 元信息、
  `#5B9CF8` 强调；状态色只用于状态。
- 统一 13px 正文 / 12px 元信息 / 15px 区块标题 / 20px 页面标题；技术微标签下限 11px；
  `TextFaint` 只用于禁用/装饰。
- FluentAvalonia 带来的原生控件状态（hover/pressed/focus/disabled）替代手写模板；
  产品色板仍是单一源。

### 2.2 Shell 与信息架构

- 200px 分组导航（工作台 / 整理 / 系统）+ 44px 命令栏 + 24px 状态栏；
  原生标题 `Engram — {page}` + DWM 深色 caption。
- 导航 active 用左侧 2px accent 条 + 选中底；待裁决 badge 只在睡眠导航/命令栏。
- 页面：总览、召回、记忆、睡眠、人格、接入、设置；页名对齐 Web。
- 命令面板：页面/动作/节点三类结果，`Ctrl+K` 打开，键盘上下 + Enter；节点搜索
  真实调用 `/api/nodes`，结果带上类型/状态/短 id。

### 2.3 证据链

- 新增 `HighlightTextBlock` + `EpisodeReaderViewModel`：按真实行号渲染 episode；
  quote 逐字定位，命中行用 accent 背景 + 半粗；截断时显示「显示前 n 行」；
  quote 不在原文时明确警告，不伪造。
- reader 在记忆检查器内覆盖打开（不是 modal），左侧列表和筛选保留；`Esc` 关闭；
  `复制 id` / `复制本段`；状态栏反馈。
- 睡眠提案复用同一个 reader；矛盾两侧节点短 id 可跳到记忆。

### 2.4 睡眠与提案

- `SleepViewModel` + `SleepView`：上次运行 job 统计、`accepted` 队列、机械复核规则、
  矛盾/重复左右并排（对象 + 引文）、感知 `DRAFT` 横幅、原始 payload。
- 通过/拒绝只调用 `/api/proposal/{id}/decide`，不改节点、不合并、不提供假撤销；
  成功后从队列移除并加载下一条，横幅与状态栏写「节点未改动」。
- 感知提案的证据如果没有引文，明确显示「只记录了 episode 引用，没有可显示的引文片段」，
  不再渲染空的引文框。

### 2.5 召回

- `RecallViewModel` + `RecallView`：查询/预算/上限/宿主、卡片（真实标题、三条分数条、
  来源、更新时间、证据数）、逐字注入预览（可选择、可复制）、全宽分项分数表。
- 召回成功后自动加载 `/api/explain`，分项分数表不是隐藏 debug 面板；只读，无假滑杆。

### 2.6 设置

- 删除自动保存；显式 `保存（Ctrl+S）` + 撤销/重新加载；脏状态与校验在保存条显示。
- 载入完整 `SettingsDto`，保存时只替换本页拥有的字段，`publish` / `advanced` /
  主题 / 密度原样回写。
- 主题/密度为只读事实；动效是真实开关，切换立即应用，保存后写回。
- 桌面召回台读取 `recall.budget/limit`（保存后立即更新）；捕获与睡眠字段当前只写入
  `settings.json`，页面明示「仅记录」，DSH hook / sleep CLI 仍读取 install/命令行配置。
- 诊断区展示 Core 版本、数据目录、数据库、schema、记录数、库大小、只读状态。

### 2.7 生命周期与网络

- 修复 `CoreProcess`：sidecar 的 stdout/stderr 全程排空，避免管道满后阻塞；
  `Dispose` 杀进程树；不再向 `%TEMP%` 写调试日志。
- 修复 `CoreClient.PostAsync`：先序列化成字符串再发 `StringContent`，保证
  `Content-Length`；否则本地 serve 返回 400（裁决、设置保存都会失败）。
- 修复 `ENGRAM_HOME` 参数顺序：`python -m engram --home X serve ...`。

### 2.8 空/错/窄屏

- 空态：总览显示队列已清空、还没有记忆、捕获命令、构成空说明；
  记忆/召回/睡眠各有自己的空态和可复制命令。
- 错误态：Core 启动失败时命令栏下方显示原因 + 重试；总览用 `IsAvailable` 隐藏所有
  「空事实」，只显示「Core 未连接」；不再显示「正在读取记忆库…」。
- 记忆详情加载失败有行内错误 + 重试；切换到另一节点时先隐藏旧详情，避免列表高亮 A、
  检查器显示 B。深链目标不在筛选窗口时列表不选错行，详情上方提示。
- 记忆列表 browse 无 total 时显示「前 200 条」并提供「加载更多」，不再把窗口大小
  当总数；搜索模式的 total 正常显示。
- 最小客户区 1080×680（外框约 1096×720）；总览/记忆/睡眠/召回/设置在 1366×768@100%
  宽度下可用；125% DPI 未验证。

## 3. 验证

- `dotnet build app/Engram.App.csproj -c Debug` 与 `-c Release`：0 warning / 0 error。
- `python -m unittest discover -s tests`：401 tests OK。
- 截图（真实窗口 PrintWindow）未随仓库发布。
- 设置用 `tools/prove-settings.ps1` 在 `ui-settings-proof` 副本上验证：
  - 改 3 个数值 + 1 个捕获开关后等 1.6s，文件仍是 800/6/200/true（没有自动保存）；
  - 点保存后为 900/4/300/false，`publish.default_target`、`advanced.read_only`、
    主题/密度原样保留；状态「已保存 · 4 项更改」；重载后仍是 900/4/300。
  - 证据：`docs/evidence/settings/*`，`app-settings-saved.png`；召回页读取到
    900/4（`app-recall-settings.png`）。
- 睡眠裁决用 `ui-decision-proof` 副本 + UIA 点「通过」：proposal 变 `approved`，
  两个 claim 节点的 `content_hash`/`updated_at`/`status` 前后完全一致，队列数由服务端
  刷新为 2。证据：`docs/evidence/decision/*`、`app-sleep-decided.png`；真实
  `~/.engram` 的 3 条提案未被裁决。
- Sidecar：`tools/prove-sidecar.ps1` 记录 app/sidecar pid，WM_CLOSE 后两者都消失，
  证据 `docs/evidence/sidecar/exit-proof.log`。
- 命令面板节点搜索用 UIA 输入「DSH」，返回两条 `DSH 插件配置` 节点。

## 4. 未完成 / 风险

- 人格、接入仍是诚实占位页；托盘、通知、全局快捷键、睡眠续跑、10 万节点虚拟化未做。
- 仍是反射绑定，开 trim 前必须迁移到 `x:DataType`；框架依赖发布体积仍大。
- Avalonia TextBox 的 automation name/value 在 UIA 树中为空（按钮/导航已命名）；
  完整屏幕阅读器支持需要后续逐个控件补 peer。
- 自动化键盘注入受 Windows 前台窗口限制；`a/d`、`j/k` 的键位分支已实现，导航后
  由 Shell 把焦点交给页面，Esc 不再被全局 KeyBinding 抢占；仍建议人工做一次纯键盘
  验收，或后续加 Avalonia.Headless 测试工程。
- 记忆列表的「加载更多」只在 >200 条时可见；本轮用 11 条数据验证了渲染，未用 200+
  条真实库做滚动/分页回归。
- 设置里的捕获/睡眠字段仍是「只记录」，不是完整接线；这是当前 Core/install 边界，
  已从文案里移除未兑现的承诺。
- 浅色主题、舒适密度、高对比度留到后续迭代；本轮 Dark + compact 是冻结选择。
- FluentAvalonia / FluentIcons 升级需要回归；token 与 Web 的漂移检测尚未自动化。

## 5. 第二轮（Review Workbench H1）

- **真实缺陷：导航后焦点从未生效。** `MainWindow.FocusPage` 原来 switch
  `ContentControl.Content`，而 Content 是页面 ViewModel；所有 case 都不匹配。改为从
  PageHost 的可视化树找 `SleepView` / `MemoryView` / `RecallView` / `SettingsView`，
  并给睡眠/记忆列表显式 `Focusable=true`。Headless 测试能稳定复现旧行为。
- **导航历史**：后退/前进按钮、Alt+←/→、鼠标侧键、命令面板动作；历史条目记页面 +
  target id，返回后重新选中；页面筛选因 VM 单例保留。滚动位置尚未恢复。
- **记忆 TableView**：列宽可调、行虚拟化；类型色条/状态点保留；Fluent base theme 的
  行选择用系统 accent，视觉上比旧的自绘选择更重，这是已知的样式债务。
- **睡眠审查**：队列/历史双视图；kind/DRAFT 筛选；多选；批量确认；历史只读并显示
  decided_by/at。批量按顺序写，部分失败逐条报错；确认前零写。
- **Headless**：`tools/test-app.ps1` 11 tests；覆盖历史栈、后退/前进、Alt+←、睡眠/记忆
  焦点、Palette Esc、Space、`a` 批量确认、筛选。`dotnet test` 受 VSTest testhost 的
  parent-exit callback access denied 影响，使用 in-process runner。
- 仍未完成：TableView 列排序、滚动位置恢复、10k 真实库回归、单条 a/d / Ctrl+S 的
  headless 写库测试、人格/接入真实页面。

## 6. 第三轮（Desktop V2 / Nocturne）

- **数据现实**：真实库 12 nodes / 0 stored edges；全屏力导向图在 11–12 个点时是散点，
  不能作为首页。V2 改为 **Memory Spine + Night Report + Trace Map**；全屏图等 Core 生成边。
- **P0 修复**：Sleep 只有一个底部操作条；有勾选时单条 `a/d`/鼠标按钮只打开批量确认；
  确认中冻结勾选/筛选/Space；`_pendingBatch` 是 ID 快照；确认前零写、确认后恰好 N 条。
- **视觉**：暖墨/骨白/铜色/moss/coral；Noto Serif SC 页面标题 28px；信息文本下限 12px；
  命令栏 40px；状态栏 26px；rail 200px；原生 caption + app icon。
- **布局**：总览 = 待裁决 + 最近编年 + 昨夜 Night Report + Library；记忆 = 虚拟化 Spine
  + Inspector + Trace Map（0 边时只画证据）；睡眠 = Night Report 带 + 统一操作条；
  设置 = 居中 900 两栏；人格/接入维持 V2.1 诚实空态。
- **窗口**：960×560 最小；placement/clamp；1096×720 实测；125% 目标；150% V2.1。
- **测试**：19 headless；`tools/prove-batch-v2.ps1` 确认前 0 approved、确认后 1 approved。
- **仍未做**：状态/遗忘、人格/接入真实页、SSE、密集表、高对比/150%、10k 真实库、
  全屏图/边生成。TableView 已从 V2 记忆视图退役，其列排序/列宽债务不再阻塞。