# Engram App（Avalonia · 无 WebView）

Engram 的原生桌面壳：**Avalonia 12.1.4 + .NET 10**，不嵌入 WebView，不改写 Core。
它 spawn 一个 `engram serve` 子进程，读取一行 JSON 握手（端口 + 一次性 token），
之后所有数据都走现有的 `/api/*`。Web 控制台保留为零安装兜底。

## 运行

```powershell
# 需要：Python 3.10+（本仓库可 import）、.NET 10 Desktop Runtime
cd C:\test\engram\app
dotnet run
```

环境变量：

| 变量 | 作用 |
|---|---|
| `ENGRAM_PYTHON` | 指定 Python 可执行文件（默认 `python`） |
| `ENGRAM_REPO` | 指定仓库根（默认从 App 目录向上找 `engram/serve.py`） |
| `ENGRAM_HOME` | 数据目录（默认 `~/.engram`） |
| `ENGRAM_START_PAGE` | `overview` / `recall` / `memory` / `sleep` / `persona` / `hosts` / `settings`（调试/截图用） |
| `ENGRAM_FOCUS_PROPOSAL` | 睡眠页启动时聚焦某条 proposal（截图/测试用） |
| `ENGRAM_FOCUS_NODE` | 记忆页启动时聚焦某个节点 id；不存在时展示行内 404 错误（截图/测试用） |
| `ENGRAM_RECALL_QUERY` | 召回页启动时预填并执行查询（截图/测试用） |
| `ENGRAM_OPEN_FIRST_EVIDENCE` | 记忆页启动时打开第一条证据（截图/测试用） |

## 已实现

| 页面 | 状态 | 数据 |
|---|---|---|
| 总览 | ✅ | `/api/core` `/api/overview` `/api/nodes`：真实计数、待裁决、最近编年、昨夜 Night Report、Library 计数 |
| 召回 | ✅ | `/api/recall` `/api/explain`：卡片 + 分项分数 + 逐字注入预览（只读） |
| 记忆 | ✅ | `/api/nodes` `/api/node/{id}` `/api/facets` `/api/episode/{id}`：虚拟化 Spine、检查器、Trace Map（证据 + 1 跳）、episode reader |
| 睡眠 | ✅ | `/api/overview` `/api/proposals` `/api/proposal/{id}`：Night Report、机械复核、矛盾并排、感知 DRAFT；统一操作条、多选批量裁决、已裁决只读历史 |
| 设置 | ✅ | `/api/settings`（GET/POST）：召回默认值、动效、publish/advanced 只读回环、诊断；捕获/睡眠字段当前仅记录，页面明示 |
| 人格 / 接入 | 诚实占位页 | 不展示假数据；给 CLI 命令与 Web 控制台替代路径 |

命令面板：`Ctrl+K`；页面/动作/记忆节点搜索；`Esc` 关闭；`↑↓` 选择，Enter 执行。
后退/前进：命令栏按钮、`Alt+←` / `Alt+→`、鼠标侧键和命令面板；跨页 target 会被记住。
其他键盘：`/` 聚焦搜索，`j`/`k` 列表移动，睡眠 `Space` 勾选批量、`a`/`d` 对选中集合请求确认（无选中时对当前提案直接裁决），设置 `Ctrl+S` 保存。
导航后 Shell 会把焦点交给页面的列表/查询框（`MainWindow.FocusPage` 需从 DataTemplate 视图取页面，而不是从 `ContentControl.Content` 取 VM）。

### 语义边界

- 提案「通过/拒绝」只改 proposal 状态，**不合并节点、不改节点内容、不提供撤销**；批量裁决逐条执行，确认前零写，部分失败逐条报错。
- 睡眠历史读取 `/api/proposals?status=approved|denied`，只读；`decided_by/at` 显示在行尾，不提供再次裁决。
- 设置是**显式保存**；保存只替换本页拥有的字段，`publish` / `advanced` / 主题 / 密度
  原样回写。主题/密度是只读事实，动效是真实开关；`recall.budget/limit` 保存后由桌面
  召回台读取。`capture.*` 与 `sleep.*` 当前只记录到 settings.json，DSH hook/睡眠 CLI
  仍读取 install 或命令行配置，设置页已改用「仅记录」文案。
- 客户区最小 960×560；启动 clamp 到工作区；1366×768@125% 可放（1096×720 实测），150% 留到 V2.1。
- episode reader 只展示真实原文；quote 缺失时明确说明，不伪造高亮。
- 本轮只做 Dark + compact；浅色/舒适密度留到后续迭代。

## 依赖

- `Avalonia 12.1.4` / `Avalonia.Desktop`
- `Avalonia.Themes.Fluent 12.1.4` — 仅作为基础 fallback 排在 `FluentAvaloniaTheme` 之前；V2 已不使用 TableView
- `CommunityToolkit.Mvvm 8.4.2`
- `FluentAvaloniaUI 3.1.0`（MIT）— 控件模板与原生感
- `FluentIcons.Avalonia.Fluent 2.1.344`（MIT）— 16px 图标
- 测试：`xunit.v3` + `Avalonia.Headless.XUnit 12.1.4`

产品 token 仍在 `Styles/Tokens.axaml`；FluentAvalonia 只提供控件模板，默认色板不参与。
V2 的记忆页使用虚拟化 Spine `ListBox`，选中态由 `SelectedStrong` + 铜色左线控制；不再依赖 Fluent 系统蓝。

## 测试

```powershell
pwsh -NoProfile -File tools/test-app.ps1
# 或：app\Engram.App.Tests\bin\Debug\net10.0\Engram.App.Tests.exe
```

测试覆盖：**19 tests**，含 `NavigationHistory` 边界、后退/前进、`Alt+←`、导航后焦点
（睡眠队列/记忆 Spine）、Palette Esc、Space 批量勾选、`a` 请求批量确认、确认中 Space
冻结、NightReport、WindowPlacement、kind/DRAFT 筛选。xUnit v3 用 in-process runner；
当前 DSH/Windows 环境里 VSTest 的 parent-exit callback 会 access denied，所以不要依赖
`dotnet test`，用上面的脚本或 exe。密集表/10k 和 a/d 真实裁决仍由 UIA/DB 证据验证。

## 构建与体积

```powershell
# 框架依赖
dotnet publish -c Release -r win-x64 --self-contained false -p:PublishTrimmed=false -o publish-fd

# 自包含（trim 需先改编译绑定，见下）
dotnet publish -c Release -r win-x64 --self-contained true -p:PublishTrimmed=false -o publish
```

**注意**：当前 XAML 用反射绑定；开启 `PublishTrimmed` 会把绑定裁掉（已实测：窗口空、
命令面板常开）。在切换为 `x:DataType` 编译绑定之前，不要发布 trimmed 版本。
引入 FluentAvalonia 后的框架依赖体积尚未重新测量，发布前请以实际产物为准。

## 结构

```
app/
├── Program.cs / App.axaml            Avalonia 入口；FluentAvalonia 深色主题
├── Styles/Tokens.axaml               产品 token 与控件样式
├── Views/                            Shell / 总览 / 召回 / 记忆 / 睡眠 / 设置 / 证据 reader / 占位
├── ViewModels/                       CommunityToolkit.Mvvm（源生成器）
├── Engram.App.Tests/                Avalonia.Headless.XUnit（不参与 WinExe 编译）
├── Controls/HighlightTextBlock.cs    引文命中高亮
├── Controls/TraceMap.cs              证据 + 1 跳的本地图
├── Services/CoreProcess.cs           sidecar + 握手 + 管道排空
├── Services/CoreClient.cs            HttpClient + JSON（snake_case）
├── Services/MotionSettings.cs        系统动画偏好 + 应用内 reduced
├── Services/WindowPlacement.cs       窗口位置/大小保存与 clamp
└── Models/Dtos.cs                    Core 契约
```

窗口：原生 caption（Win11 用 `DWMWA_CAPTION_COLOR` 钉成 `#0A0C0F`；Win10 回退 immersive dark）；app icon 为 `Assets/engram.ico`。
截图（含真实记忆数据，不随仓库发布）；可复现证据与 manifest 见
[`docs/evidence/README.md`](../docs/evidence/README.md)；设计契约见
[`DESIGN.md`](../DESIGN.md)、[`docs/adr/0001-desktop-ui-ux-direction.md`](../docs/adr/0001-desktop-ui-ux-direction.md)
与 V2 的 [`docs/adr/0002-desktop-v2-nocturne.md`](../docs/adr/0002-desktop-v2-nocturne.md)。
