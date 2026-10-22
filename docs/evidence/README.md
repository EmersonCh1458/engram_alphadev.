# 桌面端证据与复现

这是 2026-10-21 桌面 UI/UX 第二轮（Review Workbench H1）的可复核证据清单。
H1 基线 `2145216`；V2 已提交到本地 `master`。`prototype/` 是含真实快照的本地实验，未入库。

> **V2（Nocturne）补充**：`tools/test-app.ps1` 当前 **19 tests**（新增 P0 批量范围、
> Space 冻结、NightReport、WindowPlacement、Spine 焦点）；P0 的确认前 0 写 / 确认后
> 恰好 1 条 approved 证据见 [`v2-p0-batch-scope.md`](v2-p0-batch-scope.md)。H1 的
> 11-test 数字保留为历史对照。
>
> | V2 构建 | 产物 | 大小 | SHA-256 |
> |---|---|---|---|
> | Debug | `app/bin/Debug/net10.0/Engram.dll` | 633,344 B | `1FC9DE2C67C5C31BC351350B3E15F3BBAE7A5CCC8FAB81528E229FAE50B09054` |
> | Release | `app/bin/Release/net10.0/Engram.dll` | 560,128 B | `9BC2EF28A79699F9605F2A9A5A4281A94407A817077328AD8A2F185FFB5E07F1` |

## 构建

| | Debug | Release |
|---|---|---|
| 产物 | `app/bin/Debug/net10.0/Engram.dll` | `app/bin/Release/net10.0/Engram.dll` |
| 大小 | 593,408 B | 522,752 B |
| 时间 | 2026-10-21T17:18:12 | 2026-10-21T17:22:46 |
| SHA-256 | `431925FD9A74929A01BAD9B7C362591BEEA873A7E147E8A57D8600555D0979A6` | `3BD14CCF4FEA16BBCD4BABD75D299C028A17F35E921EBB78FF86325649225CF5` |

- `dotnet build app/Engram.App.csproj -c Debug` / `-c Release`：0 warning / 0 error。
- `pwsh -NoProfile -File tools/test-app.ps1`：**11 tests, 0 failed**（Avalonia.Headless.XUnit，
  xUnit v3 in-process runner）。
- `python -m unittest discover -s tests`：**401 tests OK**（54.4s）。Core 未被本轮改动。
- `dotnet test` 在当前 DSH/Windows 进程环境会因 VSTest testhost 的 parent-exit callback
  `access denied` 中止；测试脚本直接运行 xUnit v3 的 in-process runner，见 `tools/test-app.ps1`。
- 项目仍是反射绑定（`AvaloniaUseCompiledBindingsByDefault=false`）；构建通过不等于
  XAML 绑定路径全部有效，页面截图 + headless 测试是运行时验证。

## H1 行为测试（headless）

`tools/test-app.ps1` 覆盖：

1. `NavigationHistory` 前进/后退、去重、50 条上限；
2. 主壳导航到 memory 再后退/前进；
3. `Alt+←` 键盘后退；
4. 导航到睡眠后焦点进入 `ProposalList`（修复了 `FocusPage` 把 `ContentControl.Content`
   当视图、所有 case 不匹配的真实缺陷）；
5. 导航到记忆后焦点进入 `TableView`；
6. Palette 只在打开时消费 Esc；
7. Space 勾选当前提案；
8. 有勾选时 `a` 请求批量确认（不直接写库）；
9. kind/DRAFT 筛选不改变服务端队列；
10. 队列/历史、页面/目标 id 的纯逻辑边界。

## 证据

### 设置回环

复现：`pwsh -NoProfile -File tools/prove-settings.ps1`

在 `C:\test\engram\.engram\ui-settings-proof` 副本上：

- 改 3 个数值 + 1 个捕获开关后等 1.6s，文件仍是 800/6/200/true（没有自动保存）。
- 保存后 900/4/300/false；`publish.default_target`、`advanced.read_only`、theme、density
  原样保留；状态「已保存 · 4 项更改」；重载后仍是 900/4/300。
- 之后召回页读取到预算 900 / 4 张：`../shots/app-recall-settings.png`。
- 证据：`settings/{before,unsaved-after-edit,after-save}.json`、`settings/settings-proof.log`、
  `../shots/app-settings-saved.png`。

### 单条睡眠裁决

复现：`tools/shoot-app.ps1 -Page sleep -EngramHome C:\test\engram\.engram\ui-decision-proof -FocusProposal prop_696d54532fba4bfe -InvokeButton "通过（a）" -PostInvokeWaitMs 3200 -WaitMs 5000 -Out <local>.png（截图不随仓库发布）`

在 `ui-decision-proof` 副本上：

- proposal `prop_696d54532fba4bfe`：`accepted` → `approved`（decided_by=console）。
- 两个 claim 节点 `claim_3180d9bef3774e98`、`claim_8ef800424c8b4eff` 的
  `content_hash`、`updated_at`、`status` 前后完全一致。
- 队列剩余 `accepted` = 2；截图里的计数由服务端重新请求，不是本地 `Remove`。
- 证据：`decision/{before,after}.json`、`decision/decision-proof.log`、
  `../shots/app-sleep-decided.png`。

### 批量裁决 + 历史

复现：在 `ui-batch-proof` 副本启动睡眠页，UIA 勾选前两条 → 「通过选中」→「确认」；
然后 `tools/shoot-app.ps1 -Page sleep -EngramHome ... -InvokeButton "历史"` 截历史。

- 两条 proposal 变为 `approved`（`decided_by=console`），剩一条 `accepted`。
- 历史只读，行尾显示 `console · 刚刚`；没有裁决栏。
- 确认态截图：`../shots/app-sleep-batch-confirm.png`；历史：`../shots/app-sleep-history.png`。
- 证据：`batch/{before,after}.json`、`batch/batch-proof.log`。
- 批量逐条调用 `/decide`，无撤销；确认前零写；部分失败会逐条显示错误。

### Sidecar 生命周期

复现：`pwsh -NoProfile -File tools/prove-sidecar.ps1`

记录 app pid、sidecar pid 与命令，WM_CLOSE 后两个 pid 都消失。证据 `sidecar/exit-proof.log`。

## 截图

全部为真实 Avalonia 窗口的 PrintWindow 捕获；清单与生成命令见
[`../shots/README.md`](../shots/README.md)。本轮新增/更新：

- `app-sleep.png`：队列/历史、kind/DRAFT 筛选、多选。
- `app-sleep-batch-confirm.png`：两条勾选 + 批量确认文案。
- `app-sleep-history.png`：approved 只读历史 + decided_by/at。
- `app-sleep-decided.png`：单条裁决成功 + 「队列已刷新」。
- `app-memory.png`：`TableView`（类型色条/状态点、列宽可调、行虚拟化）。
- `app-overview.png`：命令栏后退/前进按钮。
- `app-narrow-sleep.png` / `app-narrow-memory.png` 等 1096×720。

## 仍未证明 / 已知限制

- **TableView 排序**：列宽和虚拟化已用；按列排序尚未实现（计划 H1 的剩余项）。
- **滚动位置恢复**：导航历史恢复页面 + target id 和筛选，但列表滚动位置未恢复。
- **10k 真实库**：TableView 行虚拟化由控件提供；本轮只验证 11 条，未做 10k 滚动压力。
- **单条 a/d / Ctrl+S**：headless 覆盖了焦点、Space、批量 `a` 和 Palette Esc；单条裁决的
  真实写库与 Ctrl+S 保存仍建议人工验收（批量写库有 UIA + DB 证据）。
- **TableView 行选择**：使用 Fluent base theme 的系统 accent 行高亮，和其余列表的安静
  `Selected` token 不完全一致；样式债务，不是数据问题。
- **焦点修复的依赖**：`MainWindow.FocusPage` 现在从未视化树找页面视图，并要求列表
  `Focusable=true`；新增页面必须遵守同样契约。
- **a/d 无撤销**：有意的 Core 契约选择；批量确认只防误触，不提供撤销。
- **捕获/睡眠设置**：仍只记录到 settings.json，hook/CLI 读取各自配置；页面已明示。
- **主题/DPI**：Dark + compact；125% DPI 未验证。
- **测试包装**：`dotnet test` 在当前环境不可用，使用 `tools/test-app.ps1`；CI 需要显式
  使用 in-process runner。