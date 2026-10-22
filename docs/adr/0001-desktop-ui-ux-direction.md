# ADR-0001：桌面端 UI/UX 方向与第一轮纵向切片

- 状态：Accepted（iteration 1）
- 日期：2026-10-21
- 决策者：项目所有者 + 实现代理
- 关联：[DESIGN.md](../../DESIGN.md)、`app/`、`engram/web/`

## 背景

Engram 已经有本机 Web 控制台（`python -m engram serve`），核心是 Python、零第三方依赖、
所有断言可回源到不可变 episode。桌面壳 `app/` 使用 Avalonia 12.1.4 + .NET 10 +
CommunityToolkit.Mvvm，不嵌 WebView，也不改 Core；启动时 spawn 一个
`python -m engram serve --port 0 --no-open --print-endpoint` sidecar，读握手后走 `/api/*`。

基线壳只有总览、记忆、设置和命令面板，视觉仍是"网页表格换了深色皮肤"：字号过小、
状态色缺语义、空/错/加载态不完整，召回/睡眠/人格/接入没有页面。本轮要把它做成
"安静的取证工作台"：界面上的每个元素都必须回答"这和可信度有什么关系"，答不上来就删。

项目所有者批准了两项此前待定的事项：

1. 如果集成成本可接受，引入 FluentAvalonia + FluentIcons；
2. 本轮只做深色主题，浅色留到单独迭代。

## 决策

### 1. 原生桌面基座，而不是 WebView 壳

采用 Avalonia 12.1.4 + .NET 10 + **FluentAvaloniaUI 3.1.0** +
**FluentIcons.Avalonia.Fluent 2.1.344**（均 MIT，net10.0 / Avalonia 12.1.0 兼容）。
FluentAvalonia 提供 Windows 原生感的控件模板、焦点/悬停/禁用行为；产品色板与间距
仍由 `app/Styles/Tokens.axaml` 控制，不把 Fluent 默认主题色当作产品色。
原生窗口标题栏 + DWM 深色 caption；不使用 `Avalonia.Themes.Fluent`，避免两套模板竞争。

不选 WebView：会重新引入网页排版和键盘/选择/拖拽的平台感问题，也无法直接使用
Avalonia 的原生窗口装饰。

### 2. 信息架构与页名对齐 Web 控制台

- 工作台：总览 / 召回 / 记忆
- 整理：睡眠 / 人格
- 系统：接入 / 设置

页名与 Web 的「睡眠」「人格」保持一致，不另造「沉淀」「分合」这类需要解释的词。
200px 固定导航 + 44px 命令栏 + 24px 状态栏；最小客户区 1080×680（外框约
1096×720，1366×768@100% 可放；125% DPI 未验证），最小宽度下记忆页仍保留
列表/检查器双栏，不做移动端堆叠。

### 3. 证据链是产品的视觉签名

记忆详情里的每条证据是一条 blockquote：左侧 2px 强调条、等宽/正文混排、命中 quote
用 accent 背景和半粗前景。`查看原文` 在检查器内打开 episode reader（不是 modal），
保留左侧列表和当前上下文；reader 显示真实行号、原文截断警告、逐字 quote 高亮和
`复制本段`。数据里没有 quote 时，明确写「只记录了 episode 引用，没有可显示的引文片段」，
不伪造高亮。睡眠提案复用同一个 reader。

### 4. 提案裁决只记录裁决，不伪装成合并

- 睡眠页只列 `accepted` 提案；`DRAFT` 感知提案带横幅：「这是感知假设，不是事实」。
- 机械复核规则逐条列出 `rule / 通过|未通过 / 原始 detail`，并显示 `n/n 通过`。
- 矛盾/重复提案左右并排：两侧节点短 id（可跳记忆）、对象、更新时间、引文原文。
- `通过` / `拒绝` 只把 proposal 状态改成 `approved` / `denied`；**不合并节点、不改节点
  内容、不提供假撤销**。底部固定说明这句话，成功后状态栏和一次性横幅都写
  「节点未改动」。
- 键盘 `a` / `d` 与按钮走同一个命令；裁决期间禁用按钮，失败保留错误并允许重试。
  立即生效，当前没有撤销通道；设置页和裁决栏明示这一点。
- 页面导航后由 Shell 把焦点交给页面（睡眠/记忆的列表、召回的查询框），否则导航按钮
  会留住焦点，`a/d`、`j/k`、`Ctrl+S` 收不到。`Esc` 只在 palette 打开时由窗口层消费，
  其余时候交给当前页（episode reader）。

### 5. 召回台展示"会被注入什么"和"为什么排在这里"

- 输入问题、预算、卡片上限、宿主后调用 `/api/recall`。
- 卡片显示真实标题（读节点详情，不拿 id 冒充标题）、类型/状态、词法/近因/总分三条
  分数条、来源、更新时间和证据数。
- 右侧是 recall 模块返回的**逐字文本**，用可选择的等宽文本显示，不做打字机效果；
  `复制` 复制原文；下方标注宿主会在外面再加一层「不可信数据」边界。
- 分项分数表全宽显示节点/类型/总分/词法/近因/来源，并在召回成功后自动加载；
  这是排序透明度的证据，不是隐藏的 debug 面板。
- 本轮召回页只读，不提供"改权重/改预算后立即重排"的伪交互；预算/上限保存后由
  桌面召回台读取（已验证 900/4 生效）。已接入宿主的 hook 仍读取 `engram install`
  写入的 profile，不把 settings.json 冒充成所有表面的单一真源。

### 6. 设置显式保存，绝不覆盖未知字段

旧实现每次 PropertyChanged 都防抖保存，并且用 `PublishSettings(null)` /
`AdvancedSettings(false)` 重建 payload，会静默清空 `publish.default_target`。本轮改为：

- 载入后保存完整 `SettingsDto`；保存时只替换本页拥有的字段，`publish` / `advanced`
  和 `appearance.theme/density` 原样回写。
- 明确的 `保存（Ctrl+S）`，`没有未保存的更改 / 未保存的更改 · n 项` 常驻保存条；
  校验失败时保存禁用并显示行内原因。
- 主题/密度是只读事实（桌面版固定 Dark + compact）；动效是真开关，切换立即影响运行时，
  保存后写回文件。
- 捕获与睡眠计划/预算当前**只记录到 settings.json**：桌面版不执行捕获或 GPU 跑批，
  DSH hook 读取 `engram install` 生成的 profile，睡眠预算由 CLI `--budget` 决定。
  页面明确写「仅记录」，不承诺未接线的效果。
- 设置页同时展示 Core 版本、数据目录、数据库、schema、记录数、库大小、只读状态；
  诊断不提供假按钮。

### 7. 状态、空态、错误态和可访问性

- 列表加载是行内骨架/「载入中…」，不是居中 spinner；空态给一句原因和一条能产生数据的
  可复制命令；错误是行内 banner + 重试，不弹 alert。
- 字号下限 11px（仅技术微标签），正文 13px、元信息 12px、页面标题 20px、区块标题 15px；
  `TextFaint` 只用于禁用/装饰，元信息用 `TextDim`。
- 按钮、列表行有可见焦点；导航和主要按钮显式设置 `AutomationProperties.Name`；
  所有写操作都要求 Core token（只在内存）。
- 人格/接入两页尚未实现，因此不放假数据或假开关：页面只说明现状、可用的 CLI 命令和
  Web 控制台替代路径。

## 备选方案与取舍

| 方案 | 结论 | 原因 |
|---|---|---|
| WebView 包壳 | 拒绝 | 网页排版与键盘/选择手感，回到"网页换皮" |
| SukiUI 主题 | 拒绝 | 偏装饰/消费级，和取证工作台气质冲突 |
| 只做 FluentAvalonia 默认主题 | 拒绝 | 默认色板与 Web 控制台 token 漂移 |
| 继续自动保存 | 拒绝 | 会覆盖 `publish.default_target`，不可接受的数据风险 |
| 裁决后合并节点 / 撤销条 | 拒绝 | Core 没有可靠合并/撤销契约，做了就是假承诺 |
| 用 modal 展示 episode 原文 | 拒绝 | 丢上下文，证据核对需要和提案并排 |
| 召回页做权重滑杆 | 拒绝 | Core 没有该契约，滑杆只会制造"有效"的错觉 |

## 后果

正向：

- 原生窗口、原生焦点/标题栏、无 WebView；桌面版与 Web 共用同一套设计 token 和页名。
- 证据链从记忆到 episode 原文高亮 ≤1 次点击；裁决语义诚实，不会静默改节点。
- 设置保存可回环 `publish` / `advanced`，并有真实测试证据；召回预览逐字一致。
- 空、加载、错误、DRAFT、引文缺失等状态都有明确文案，而不是靠颜色或空白猜。

代价与未完成项：

- 每个页面都需要独立的 View/ViewModel；FluentAvalonia 是新的主题耦合点，升级需回归。
- 仍是反射绑定（`AvaloniaUseCompiledBindingsByDefault=false`），开启 trim 前必须迁移
  到编译绑定；框架依赖发布体积仍大。
- 人格/接入仍是诚实的占位页；托盘、系统通知、全局快捷键、睡眠续跑、10 万节点虚拟化
  未在本轮实现。
- 浅色主题、舒适密度、高对比度模式留到后续迭代；本轮只验证深色 + 紧凑。
- 裁决没有撤销；这是有意选择，不能通过 UI 假装有。
- 自动化键盘验证受 Windows 前台窗口限制（DSH Web GUI 保持前台，SetForegroundWindow
  被拒）；本轮用 UI Automation 验证了按钮/保存/裁决链路，并新增 Avalonia.Headless.XUnit
  覆盖后退/前进、`Alt+←`、导航后焦点、Palette Esc、Space 勾选和 `a` 批量确认。
  单条 `a/d` 的真实写库仍建议人工做一次纯键盘验收（批量路径已有 UIA + DB 证据）。
- 记忆列表 browse 模式没有 total，UI 在有更多时显示「前 200 条」并提供「加载更多」；
  不是完整分页，但不再把 200 当总数。深链目标不在当前筛选窗口时，列表不保留错误
  选中，详情上方显示「不在当前筛选结果中」。

## Iteration 2：Review Workbench（H1）

第二轮不新增页面，只把「提案 → 证据 → 判断 → 回到原处」做连续：

- **导航历史**：`NavigationHistory` 记录 page + target id，命令栏后退/前进、`Alt+←/→`、
  鼠标侧键和命令面板共用；页面 VM 单例保留筛选，返回时 target 重新选中。
- **焦点修复**：`MainWindow.FocusPage` 原来 switch `ContentControl.Content`，那里是
  ViewModel 而不是视图，所有 case 都不匹配，焦点实际从未交给页面；改为从未视化树
  找页面视图，并给睡眠/记忆列表显式 `Focusable=true`。Headless 测试覆盖。
- **记忆 TableView**：Avalonia 12.1 的只读 `TableView` 替代手写列头/行；列宽可调、
  行虚拟化，类型/状态继续用 token 色条和点。为 TableView 行主题引入
  `Avalonia.Themes.Fluent` 作为 **base theme**（排在 FluentAvaloniaTheme 前），
  其余控件仍由 FluentAvalonia 拥有；行选择使用 Fluent accent，和安静列表选择存在
  已知视觉差异。
- **睡眠审查**：队列/历史双视图；kind + DRAFT 筛选；多选；批量通过/拒绝必须确认，
  顺序执行，部分失败逐条报错；历史只读并显示 `decided_by/at`。单条 `a/d` 快路径保留。
- **测试**：`app/Engram.App.Tests` 使用 Avalonia.Headless.XUnit + xUnit v3，11 条测试；
  `tools/test-app.ps1` 直接跑 in-process runner（当前 DSH/Windows 环境的 VSTest testhost
  父进程回调会 access denied）。

未完成 / 下一轮：TableView 列排序（当前只有列宽与虚拟化）、滚动位置恢复、10k 真实库回归、
单条 a/d 的 headless 写库测试、设置 Ctrl+S 的 headless 测试、人格/接入真实页面。

## 验证证据

- `dotnet build app/Engram.App.csproj -c Debug`：0 warning / 0 error。
- 截图（全部为真实 Avalonia 窗口，PrintWindow 捕获）：
  - 本地截图、`app-empty.png`、`app-error.png`
  - `app-memory.png`、`app-memory-error.png`、`app-evidence.png`
  - `app-sleep.png`、`app-sleep-contradiction.png`、`app-sleep-decided.png`、
    `app-sleep-batch-confirm.png`、`app-sleep-history.png`
  - `app-recall.png`、`app-recall-settings.png`
  - `app-settings.png`、`app-settings-tall.png`、`app-settings-saved.png`
  - `app-palette.png`
  - `app-persona.png`、`app-hosts.png`
  - `app-narrow-overview.png`、`app-narrow-memory.png`、`app-narrow-sleep.png`、
    `app-narrow-recall.png`、`app-narrow-settings.png`
- 设置在 `C:\test\engram\.engram\ui-settings-proof` 副本上用 `tools/prove-settings.ps1`
  验证：改 3 个数值 + 1 个捕获开关后等 1.6s，文件仍是 800/6/200/true（没有自动保存）；
  保存后为 900/4/300/false，`publish.default_target`、`advanced.read_only`、
  主题/密度原样保留；重载后仍是 900/4/300。证据：
  `docs/evidence/settings/{before,unsaved-after-edit,after-save}.json`、
  `settings-proof.log`、本地截图。
  之后打开召回页确认预算 900 / 4 张生效：本地截图。
- 睡眠裁决在 `ui-decision-proof` 副本上用 UIA 点「通过」验证：proposal 变 `approved`，
  两个 claim 节点的 `content_hash`/`updated_at`/`status` 前后完全相同；队列数由服务端
  刷新得到 2。证据：`docs/evidence/decision/{before,after}.json`、
  `decision-proof.log`、`app-sleep-decided.png`。真实库的 3 条提案仍未裁决。
- Sidecar 生命周期：`tools/prove-sidecar.ps1` 记录 app pid、sidecar pid 与命令，WM_CLOSE
  后两个 pid 都消失；证据 `docs/evidence/sidecar/exit-proof.log`。
- 批量裁决：`tools/shoot-app.ps1 -CheckFirstN 2 -InvokeButton "通过选中"` 捕获确认态；
  UIA 勾选前两条并确认后，DB 中两条变 `approved`（`decided_by=console`），剩一条
  `accepted`。证据 `docs/evidence/batch/{before,after}.json`、`batch-proof.log`，
  历史截图 `app-sleep-history.png`；节点内容未被 `/decide` 改动。
- Headless：`pwsh -NoProfile -File tools/test-app.ps1` → 11 tests, 0 failed；覆盖
  NavigationHistory 边界、后退/前进、`Alt+←`、睡眠/记忆页面焦点、Palette Esc、Space
  勾选、`a` 批量确认请求、kind/DRAFT 筛选。

## 后续

1. 人格/接入真实页面（persona 锚块、宿主矩阵、install 计划）；
2. 编译绑定 + trim 验证；token 单一源生成与漂移测试；
3. 托盘/通知/全局快捷键、sidecar 异常重启与 Job Object；
4. 浅色主题、舒适密度、高对比度；
5. 单条 a/d / Ctrl+S 的 headless 写库测试（需要 Core seam 或 HTTP fixture），以及
   真实 10k 节点的 TableView 滚动回归。
