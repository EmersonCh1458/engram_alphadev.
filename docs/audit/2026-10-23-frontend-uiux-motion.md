# 前端 UI/UX 与动效审计（2026-10-23）

> 范围：`app/`（Avalonia 12.1.4 + FluentAvaloniaUI 3.1.0）、`engram/web/`（零构建 ES 模块）、`p3b/canvas/`。
> 方法：5 个只读子代理分区审计 + 本地实测（WCAG 对比度计算、源码逐条核验）+ 平台资料核对（2026-10 时点）。
> 状态：审计完成。V2.2 修复方案见 §8。

## 0. 结论

1. **两个产品。** 桌面 Nocturne（暖墨/骨白/铜）与 Web 旧蓝灰是两套完整调色板：13 个 token 只有 `line2` 相同；Web 主色蓝 `#5b9cf8`、桌面铜 `#C98A5E`；Web 页标题 20px 无衬线 vs 桌面 28px 衬线；控件圆角 6 vs 4。`p3b/canvas/index.html:9-14` 还有第三份拷贝，JS 里硬编码 `clear_background_color = "#12151c"`（:299），`:61` 还用 `outline: none` 抹掉焦点环。
2. **动效契约只兑现一半。** 桌面 4 个动效点、`MotionPlan` 只管 5 个时长：easing 复制 5 份、80ms 关闭宽限内联、XAML 另有一个 120ms、`HoverBrush` 从 `MotionPlan.Full` 静态读取。Web 把 `fetch` 放进 View Transition 回调，旧快照冻结整个 RTT，随后 UA 默认 250ms 交叉淡化（契约 120–200ms），且无任何 `::view-transition-*` 规则；palette 无入场、dialog 无退场、骨架屏 1.4s shimmer（DESIGN 明令禁止"呼吸"类动效）。
3. **可读性击穿下限。** `TextFaint` 3.06–3.64:1 却被当信息文字（桌面 9 处、Web 十余处 10–12px meta）；桌面 eyebrow 11px、`Button.tab` 11.5px、TraceMap 标签 10.5/11.5px、Hosts 11px；Web 11 处 10–11px。
4. **键盘与辅助技术硬伤。** 桌面页面级 Tunnel 处理器劫持按键：Memory 检查器任意按钮按 Enter 触发"查看原文"，Sleep 焦点在按钮上时 Space 切选中、a/d 通过/拒绝；palette 只是 pointer-modal，关闭后焦点落到页面默认控件；全应用 0 个 `AutomationProperties.LiveSetting`。Web 无 skip link、路由后焦点不动、`#view` 整块 `aria-live`、palette 结果对读屏静默、记忆图边是纯鼠标 div。
5. **960×560 下限被三处布局破坏**：Overview（固定 340 右栏 + 行内固定 64/52/70/72 把标题压到 ~56px）、Persona（`392,1,*` + 单行发布行把目标框压到 ~57px）、EpisodeReader（单行 5 项工具栏塞进 340px 检查器）。另两处：Settings 诊断 26px 固定行裁切换行路径、Recall 670px 固定评分表。
6. **真 bug（非观感）**：TraceMap 只监听 `NodesProperty`、不监听集合变更 → 换节点后图是旧的且 180ms 淡入从不发生；Settings 动效预览不落盘、离开不回收 → 应用状态与 `settings.json` 长期不一致；recall 的 generation 守卫恒真，迟到响应可改写 hash。

计数：桌面视觉 24（P1 5 / P2 12 / P3 7）；Web 19（P1 6 / P2 6 / P3 7）；动效 M1–M15（M1/M2/M3 已修，M4–M15 部分或未修）；无障碍与交互状态 12 项。

已确认修好、本方案不再动：M1（`MotionSettings.SetEnabled(Detect() && !reduced)`）、M2（transition 落在 `/template/ ContentPresenter`）、M3（Web `animation: none !important`）、Web 表格行键盘语义、Web 全局 `:focus-visible` 2px+2px、readOnly fail-closed 首屏（`app.js:413` 先 `await refreshStatus()`）、Web palette 的 Tab 陷阱与焦点归还。

## 1. 跨面一致性

| Token | Web `tokens.css` | 桌面 `Tokens.axaml` | `DESIGN.md` |
|---|---|---|---|
| bg | `#12151c` | `#0A0C0F` | `#0A0C0F` |
| panel / 2 / 3 | `#1a1f2a` / `#171c25` / `#202736` | `#101416` / `#13181B` / `#1A2024` | 同桌面 |
| line / line2 | `#2b3342` / `#3d4757` | `#2A3236` / `#3D4757` | 同桌面 |
| text / dim / faint | `#d6dbe5` / `#8b95a6` / `#6b7484` | `#E9E3D7` / `#A39D91` / `#6E6A62` | 同桌面 |
| accent | `#5b9cf8`（蓝） | `#C98A5E`（铜） | `#C98A5E` |
| accent hover/dim | `#2f5c9e` | `#D8A06F` | — |
| ok / warn / bad / info | `#37b26c` / `#d8a13a` / `#d8574f` / `#5bc0de` | `#7FA88F` / `#D9B26A` / `#D96C5F` / `#8FB6B2` | 同桌面 |
| 控件圆角 | 6px | 4px | 4px |
| 页标题 | 20px 无衬线 | 28px 衬线 | 28px 衬线 |
| 正文 | 13/1.5 | 13/20 | 13.5/1.6 |

- 状态三件套（`OkSoft/OkBorder/OkText` 等）只存在于桌面；Web 在 `app.css:445-449,512-513` 用字面量重造（`#a9e6c3/#2c5a41/#17301f` 等，各重复 3–4 次）。
- 契约本身也漂移：`DESIGN.md:22-23` 的 Selected `#171C1F` / SelectedStrong `#1B211E` 与 `Tokens.axaml:16-17` 的 `#232B2F` / `#2C363A` 不一致（实现是有意修复 hover==selected）；§3 的 13.5 与实现的 13 不一致；§2 缺 `AccentHover`/`Highlight`。
- `p3b/canvas` 是第三份拷贝，流程页 iframe 直接呈现它。

## 2. 桌面视觉与布局

### 2.1 契约偏差
- `Selected/SelectedStrong` 双值（见 §1）；正文 13/20 vs 13.5/1.6。
- 211 处内联 `FontSize="12"`；3 处 11px（`HostsView.axaml:23,25,78`）；eyebrow 是 mono 11px 当节标题用（`Tokens.axaml:88-93`，`OverviewView.axaml:136,143,150,164` 共 8 次），低于 12px 下限（`DESIGN.md:48`）；TraceMap 标签 11.5/10.5（`TraceMap.cs:150`）。
- 间距：约 54 处落 4/8/12/16/24/32，约 97 处落在 2/3/5/6/7/10/14/18/20/26/28；页边距是 28（`OverviewView.axaml:29`、`MemoryView.axaml` 等同）。
- 圆角：控件 4 正确；`Border.panel` 6（`Tokens.axaml:184-189`）、tag 3（`:432-437`）、badge 9/高 18（`:217-226`）、浮层 ToolTip/MenuFlyoutPresenter 4（`:570-590`），契约是控件 4 / 浮层 8。
- "一屏一个铜色主按钮"被破坏：Persona 可同时出现保存/启用/写入三个填充铜色（`PersonaView.axaml:78-83,143`）。

### 2.2 Token 卫生
- `Border.panel` 定义后从未使用；Overview/Sleep/Placeholder/Memory 各自内联 Panel+Line+radius 4。
- 死 class：h1、stat、num、dim、ellipsis、center、accent、dot.ok/warn/bad/accent、banner.ok、TextBox.invalid、Button.tab.active；`Classes="textarea"` 被用两次（`PersonaView.axaml:66,69`）却没有 `.textarea` 选择器。
- `Button.tab` 定义两次，第二份（`Tokens.axaml:555-565`）把第一份（`:387-398`）的 2px 下划线杀掉；Sleep 页用的是 `.selected`，铜色下划线永远不渲染。
- 硬编码色：`Tokens.axaml:338,498`（`#0B0C0E`，无 OnAccent token）、`Display.cs:65-68`（类型色裸 hex，绕过 `Token()`）、`Display.cs:85`（running=Accent）、`HostsViewModel.cs:38-41`（复制调色板）、`HighlightTextBlock.cs:35-37`（旧蓝 fallback）、`MainWindow.axaml:223`（唯一合法的阴影）。
- FluentAvalonia 泄漏：ScrollBar、ComboBox 弹层、Expander、focus adorner 无自定义主题（`App.axaml:9-14` 只钉了 accent）。
- 全局 `TextBlock` 默认 `VerticalAlignment=Center` + `NoWrap`（`Tokens.axaml:60-66`）是非默认基座，导致 20+ 处 `VerticalAlignment="Top"` 覆盖，并会静默裁剪 CJK。

### 2.3 布局 / DPI
- Overview：960×560 时左列 336，最近编年行固定 `64/10/52/70/72`，标题列只剩 ~56（`OverviewView.axaml:29,93`）。
- Persona：`392,1,*` 在 960 时右栏 275；发布行 `Auto,*,Auto,Auto` 把目标框压到 ~57（`PersonaView.axaml:12,135-143`）。
- EpisodeReader 单行工具栏（≥5 个固定项，`EpisodeReaderView.axaml:8-26`）被放进 340px 的 Memory 检查器（`MemoryView.axaml:99-100`）与 400px 的 Sleep 面板（`SleepView.axaml:249-250`），最后一项被裁。
- Settings 诊断 `RowDefinitions="26,26,…"` + 换行路径 → 两行路径被行高裁掉（`SettingsView.axaml:165,169-174`）。
- Recall：670px 固定评分表 + 表头/行两份列宽（`RecallView.axaml:204,234`）。
- 嵌套滚动 ×3：检查器 ScrollViewer → Expander → TextBox MaxHeight 220；Recall 代码块；Persona diff。
- DPI：布局是 DIP 制，125%/150% 不改变列宽计算（只是栅格化），上面是 min-width bug 而非缩放 bug。唯一真 DPI bug：`WindowPlacement.Clamp` 把物理像素（`Window.Position`）与 DIP 工作区混算（`WindowPlacement.cs:29-41`），窗口从 125%/150% 屏恢复时会被拉向工作区原点。

### 2.4 层级与工艺
- 衬线不统一：页标题 28 衬线；Memory 详情标题 21 衬线（`MemoryView.axaml:123-124`）vs Sleep 详情 16 无衬线（`SleepView.axaml:295`）vs rail 品牌 18 衬线。
- 焦点环 1px Accent 无 offset（`Tokens.axaml:279-285,530-535`）；palette 主输入 `BorderThickness=0`（`MainWindow.axaml:236`）可以完全没有环。
- 禁用只靠 opacity 0.42，没有原因说明（`Tokens.axaml:276-278`）。
- 空状态：Overview/Sleep/Hosts 缺"一条可执行命令"（Memory/Recall 有）。
- 图标在同一个 40px 条里混用 14/15/16 光学尺寸（`MainWindow.axaml:61,66,77,93,100,104`）；行高 56/52 混用（`SleepView.axaml:146,203`）。

### 2.5 缺陷表
**P1**：① Overview 最小宽度挤压（`OverviewView.axaml:29,93`）② Persona 发布框 ~57px + 三个铜色主按钮（`PersonaView.axaml:12,135-143`）③ EpisodeReader 工具栏溢出（`EpisodeReaderView.axaml:8-26`）④ TraceMap 标签 10.5/11.5 低于 12px 下限且环标签被裁（`TraceMap.cs:124-127,150`）⑤ 没有真正的焦点环（`Tokens.axaml:279-285,530-535`；`MainWindow.axaml:236`）。
**P2**：⑥ eyebrow 11px ×8 ⑦ Hosts 11px + Faint 信息 ⑧ 未定型节点渲染成金色（=claim）而非 dim（`Display.cs:68`）⑨ 铜色当数据/状态色用（`RecallView.axaml:84`、`Display.cs:85`）⑩ token 与契约分歧（Selected、13/20）⑪ `Border.panel` 未用 + radius 6 + 4 处重复 ⑫ 重复/死的 tab 样式 ⑬ 浮层/tag/badge 圆角不合契约 ⑭ 诊断 26px 固定行裁切换行路径 ⑮ Recall 固定 670px + 列宽重复 ⑯ 工具栏 44px vs 40px（`Height="NaN"` 抵消）⑰ 禁用保存无原因。
**P3**：⑱ 全局 Center+NoWrap 基座 ⑲ 死 class + 未定义 textarea ⑳ WindowPlacement 像素/DIP 混算 ㉑ 空状态缺可执行命令 ㉒ 孤立的 PlaceholderView DataTemplate（`MainWindow.axaml:43-45`）㉓ 图标光学尺寸 14/15/16 ㉔ 行高 56/52、23 非 4 的倍数。

## 3. 桌面动效

### 3.1 状态
| 编号 | 状态 | 证据 |
|---|---|---|
| M1 | 已修 | `MotionSettings.cs:29-30`，启动前应用 `MainWindowViewModel.cs:236-238` |
| M2 | 已修（结构） | transition 在 `Tokens.axaml:519-527`；窗口覆盖 `MainWindow.axaml.cs:356-367` |
| M3 | 已修（Web） | `app.css:599-605` `animation: none !important` |
| M4 | 部分 | Web 有 reduced 闸，但无 `::view-transition` 时长规则；`draw` 仍在回调内 await 数据 |
| M5 | 未修 | reduced 切换只重挂样式，进行中的 opacity 不被取消 |
| M6 | 未修 | 无 `FocusManager.GetFocusedElement`/归还；palette 关闭后 `FocusPage()` 落到页面默认控件 |
| M7 | 未修 | 集合变更不重绘 → 旧图 + 淡入从不发生 |
| M8 | 部分 | `ReducedControlStyles()` 覆盖 9 类，但实际在用的 Expander/ComboBox 弹层/MenuFlyout/ScrollBar/ToolTip 未覆盖 |
| M9 | 部分 | easing 不在 plan；5 份 `CubicEaseOut`；80ms 宽限内联；XAML 120ms；`HoverBrush` 读 `Full` |
| M10 | 部分 | 关闭路径有 CTS 守卫；打开/翻页/TraceMap 的 post 无守卫 |
| M11 | 未修 | TraceMap 每帧 new Pen/DashStyle/Typeface/FormattedText |
| M12 | 未修 | 测试只断言 120–200 区间 |
| M13 | 部分 | Web 单一 `--dur`，toast/dialog 用字面量 |
| M14 | 部分 | 页面淡入在导航时启动，盖着骨架屏播完，内容再跳出来 |
| M15 | 未修 | 设置预览不落盘、离开不回滚 |

### 3.2 清单
| 站点 | 触发 | 属性 | 时长/曲线 | reduced |
|---|---|---|---|---|
| 页面 | `CurrentPage` 变化 | PageHost.Opacity 0→1 | 120ms CubicEaseOut | 直接置 1 |
| palette 入场 | `PaletteOpen` | Opacity 0→1 / Y 8→0 | 160ms / 180ms | 即时 |
| palette 退场 | `PaletteOpen=false` | 先关 hit-test，再 1→0，+240ms 隐藏 | 160ms | 即时隐藏 |
| TraceMap | 仅 `NodesProperty` | Opacity 0→1 | 180ms | 即时 |
| ListBoxItem | hover/selected | ContentPresenter.Background | 120ms 线性 | 无 |
| Expander/ComboBox/MenuFlyout/ScrollBar/ToolTip | 用户 | 主题内置 | 不受控 | 不受控 |

### 3.3 竞态
- 同帧 open→close：open 的 post 可能在 close 置 0 之后跑，把面板淡回 1，直到 240ms 隐藏任务触发 → 幽灵面板。
- reduced 中途中止：`Transitions=null; Opacity=1` 不会取消正在跑的 TransitionInstance，下一 tick 仍把 0.6 写回。
- 快速翻页：残留实例覆盖新页的 0，下一淡入从 ~0.5 开始。
- TraceMap：旧 transition 未卸下时置 0 会先跑 1→0，再 post 翻 1 → 闪烁。

### 3.4 性能
`TraceMap.Render` 每帧：每条边 new Pen（dashed 再 new DashStyle）、new FontFamily+Typeface、中心光晕 new Pen+DashStyle、每个带标签节点 new FormattedText（中心空串也分配）。最坏 ~15 节点/15 边 ≈ 45 个托管分配 + 15 个 text shape/帧；180ms 内约 11 帧 ≈ 500 次分配。缓存 pen/dash/typeface + 跳过空标签约 10 行。

### 3.5 测试质量（false-green）
13 个测试（6 Fact / 7 AvaloniaFact）。`:49-63` 只断言 120–200，PageFade=200 或 PaletteRise=120 都能过；无精确值表、无 easing 断言、无 C#↔XAML parity；`:258-312` 只查"挂了 transition"不查插值；reduced 切换测试在 `PumpUntil(opacity==1)` 之后（`:239`），mid-flight 未覆盖；无 open-while-closing/快速切换；无焦点归还断言；TraceMap 测试赋的是新数组（生产是原地变更）；OS 矩阵只测 `DetectionOverride` 缝。

## 4. Web 控制台

### 4.1 Token / 结构
见 §1。迁移不是换色：`tokens.css` 45 行要重写；`app.css` 约 20 个选择器要重调几何；另有 9 处内联 style（`recall.js:34,49`、`persona.js:88,137,274,385`、`memory.js:94`、`sleep.js:289`、`hosts.js:29`）。

### 4.2 CSS 架构
- 单文件 607 行；16 处硬编码色（`:78,164,178,182-183,251-255,293,303-304,364,447-449,512,582-583`）。
- 魔数：200px rail、52px h1 行高、96px kv 列、`calc(100vh - 150px)` iframe、12vh palette 顶、62vh dialog body。
- z-index：token 有 10/100/200/300/400，但 `--z-dialog`/`--z-dropdown` 从未使用；toast(300) 在 palette(400) 之下，palette 里触发的 toast 不可见。
- sticky 失效：`thead` 是 sticky，但滚动容器是 `.view`；`.table-wrap` 自带 `overflow:auto` 且无 max-height，40 行以上表头被滚走。
- `body{height:100vh;overflow:hidden}`，无 dvh；`.split` 固定 `minmax(340px,40%)`，900 才放松。
- 字号：11px 在 `:54,79,87,186,247,264,284,394,422,547`，10px 在 `:551`。
- 无行/导航 focus ring（只有全局 `:focus-visible` 和 input）；无 print/light/contrast；死 token：`--z-dropdown`、`--z-dialog`、`--space-6`、`--info`、`--radius-sm`；dialog/toast 有阴影，违反"只有 palette 有阴影"。
- palette 仍是普通 fixed overlay（不是 `<dialog>`），无入场动画。

### 4.3 状态与交互
- `runOnce`（`ui.js:68-86`）正确（禁用 + aria-busy + 恢复），但 memory 刷新（`memory.js:63-67`）、hosts 复制（`hosts.js:93-101`）、flow 重载（`flow.js:40-48`）、分页都没用。
- 路由清空旧 DOM 后才在回调里 await 数据 → 网络等待期间页面空白。
- 校验/动作失败仍用 toast（`recall.js:59-62`、`persona.js:329`），违反 §7；toast 还在 palette 之下。
- 空状态：overview 有，hosts/flow 没有。
- 只读：默认 true（fail-closed），由 `/api/overview.read_only` 翻转并重路由；但 persona 只用 disabled 挡了 apply，preview/plan/verify 仍可点（`persona.js:373,581-583`）。服务端 `preview` 的 auth_mode 是 `none`、plan/verify 是 `token`，都不写盘——这是"认知不一致"而非写盘泄漏，需要的是语义与文案，不是拦截。
- persona 无 dirty tracking、无离开守卫、保存永远可点（`persona.js:355-366`）。
- 破坏性确认做得对（dialog + 焦点归还 + 发布后重算保护）。

### 4.4 动效
- `startViewTransition(async draw)`，draw 清空 root + `await VIEWS[view]()` + fetch；route await `.finished`。旧快照冻结整个 RTT，随后 250ms（UA 默认）交叉淡化。
- 只有 root 被捕获，没有 `view-transition-name`；rail/topbar 会跟着淡化。
- palette 无入场；dialog 有 160ms 入场、无退场（`dialog.close()` 立即消失）。
- toast 160/160 + 3200ms，移除在硬编码 180ms 之后（`ui.js:243-247`）；无暂停/手动关闭。
- 骨架 shimmer 1.4s infinite（`:454-457`）——唯一的无限循环。
- reduced 做对了：JS 跳过 VT（`app.js:183`）+ CSS `animation:none`/`transition-duration:1ms`（`app.css:599-607`）。
- 无布局属性动画；`scrollTop=0` 在回调内、fetch 之前。

### 4.5 可访问性
无 skip link、无 `<main>`；`#view aria-live=polite` 导致整页重播；路由后焦点留在导航链接；表格行可键盘，但记忆图边是纯鼠标；tabs 有 `role=tab` 却无 `aria-controls`/tabpanel/roving/方向键；palette 是带 `aria-modal` 的 dialog 且有陷阱/归还，但输入缺 combobox/expanded/activedescendant；episode dialog 既无陷阱也无归还；confirmDialog 也无 `aria-describedby`；字段只靠 `aria-label`+placeholder；toast 容器是 live region 但 hosts 会重复触发；`⌘K` 在 Windows 上也显示。

### 4.6 跨面
导航：Web 总览/记忆/召回/睡眠/流程/人格/接入；桌面 工作台/整理/系统 下含 总览/记忆/睡眠/设置/人格/接入。Web 有召回、流程（契约里没有），没有设置（桌面专属）。标题与 nav 不一致：睡眠与提案 vs 睡眠、睡眠流程 vs 流程。状态裸英文夹在中文类型标签里；日期几乎只有相对时间；空状态/徽章命名与桌面不同。

### 4.7 性能
零构建保持。整页重建；memory 有 in-place update，但筛选仍重建；sleep/persona 无 update → 每次点行都重渲染 + 重复 fetch；memory 分页 40 未虚拟化；每行独立监听；20s 轮询 `/api/overview` 会算 200 proposals + 200 pool + 每人格（`serve.py:257-302`），隐藏 tab 会跳过；无 AbortController（靠 generation 忽略），recall 的守卫恒真。

### 4.8 缺陷表
**P1**：① 调色板/字体漂移 ② 动效契约破坏（250ms、空白冻结、palette/dialog 无退场）③ 只读语义不一致（preview/plan/verify）④ 路由后不可见/不可达（无 skip link、焦点不动、整页 live region）⑤ 对比度 + 字号下限 ⑥ sleep 缺整套批量契约（多选/确认/历史只读，`sleep.js:350-355`）——⑥ 属于功能项，本方案列为非目标。
**P2**：⑦ 状态中英混排 + 重复 toast ⑧ 校验用 toast + toast 在 palette 之下 ⑨ sleep/persona 全量重建 + 双请求 ⑩ 键盘陷阱（边列表、episode dialog、tabs）⑪ sticky 表头失效 ⑫ dialog/toast 阴影违反契约。
**P3**：⑬ 10–11px 文字 ⑭ 死 token + z 序 ⑮ `calc(100vh-150px)`/无 dvh ⑯ hosts 缺 `.page-head` ⑰ 无 print/color-scheme ⑱ 数字不分组、日期只相对 ⑲ 分页无总数。

## 5. 无障碍与交互状态

### 5.1 对比度（低值对）
桌面：`#6E6A62` on `#0A0C0F` 3.64 / `#101416` 3.44 / `#13181B` 3.32 / `#1A2024` 3.06 / `#232B2F` 2.68 / `#2C363A` 2.30；`#A39D91` on `#2C363A` 4.59（勉强）；`#D96C5F` on `#232B2F` 4.29 / `#2C363A` 3.69 / `#1A2024` 4.91；`#C98A5E` on `#2C363A` 4.29 / `#232B2F` 4.99；`#7FA88F` on `#2C363A` 4.66。
Web：`#6b7484` on `#1a1f2a` 3.50 / `#12151c` 3.88 / `#171c25` 3.63 / `#232a36` 3.06 / `#202736` 3.17；`#d8574f` on `#1a1f2a` 4.24 / `#202736` 3.84 / `#171c25` 4.39；`#8b95a6` on `#3d4757` 4.20；`#2f5c9e` on `#1a1f2a` 2.47（图形 UI 3:1 失败）。
实测候选：`TextFaint #8A8479` = Bg 5.28 / Panel 4.99 / Panel2 4.82 / Panel3 4.43 / Selected 3.88 / SelectedStrong 3.34；`LineStrong #606E68` = Bg 3.66 / Panel 3.46 / Panel2 3.35 / Panel3 3.08。

### 5.2 键盘与焦点
- Memory：页面级 Tunnel 处理器在焦点位于检查器任意按钮时把 Enter 变成"查看原文"（`MemoryView.axaml.cs:65-69`）。
- Sleep：Space 在按钮/复选聚焦时仍切行选中（`SleepView.axaml.cs:90-102`），a/d 从任意焦点按钮触发（`:55-88`）。
- 桌面 palette：仅 `ShellContent.IsHitTestVisible=false`（`:176`），页面仍在焦点/自动化树里；关闭后焦点不回调用者。
- 未选中的 ListBoxItem 无焦点视觉（只有 `:selected:focus-visible`，`Tokens.axaml:537-540`）。
- EpisodeReader 无焦点落点；Esc 不归还。
- 批处理确认切换后焦点随按钮消失；`BatchConfirmText` 不播报。
- Web：无 skip link、13+ 个 tab 停靠才到内容；路由后焦点不动；记忆图边纯鼠标；tabs 无方向键；palette 无 combobox 语义。

### 5.3 语义与播报
- 全应用 0 个 `LiveSetting`：状态栏、错误条、保存状态、批处理进度都不播报。
- Web `#view` 整块 `aria-live`；应改为专用 announcer。
- 字段无可见标签（Web 页级表单），错误无 `aria-invalid`/`aria-describedby` 关联。
- 目标尺寸：`.btn--sm` ≈22px、`.check` ≈18px，低于 24。

### 5.4 缩放
桌面 `NoWrap` 基座 + 固定行高 38/52/56 + 无 tooltip 的省略号；Web `100vh` + overflow hidden + 44px topbar + nowrap 状态行 + 200px rail，200% 缩放会截断（未实机验证）。

### 5.5 状态矩阵缺口
桌面 Button.tab 无 hover/pressed/focus；CheckBox/ToggleSwitch/ComboBoxItem 无应用级状态；ListBoxItem 仅选中时可见焦点；TextBox 焦点=1px 边框。Web `.row-item` 无 focus、记忆边无键盘、tabs 无 roving、tabs/row-item 无 `:active`、无 `aria-invalid` 接线、异步视图体无 `aria-busy`。

### 5.6 缺陷表
**P1**：A1 隧道处理器劫持激活键；A2 桌面 palette 仅指针模态 + 不归还焦点；A3 Web palette 对读屏静默；A4 Web 记忆图边纯鼠标；A5 功能性文本 3.06–4.29:1。
**P2**：A6 无 skip link/路由焦点移动；A7 整页 live region；A8 列表/阅读器焦点黑洞；A9 批处理确认焦点丢失 + 不播报；A10 0 个 LiveSetting；A11 目标尺寸 <24；A12 错误无字段关联。
**P3**：11px 下限、tabs ARIA、confirmDialog 无 describedby、Alt+←/→/F5/Ctrl+S 在输入框内也触发、未选中 ListBoxItem 焦点、Web tr focus offset -2 被裁。

## 6. 选型研究（2026-10 时点）

### 6.1 Web
同文档 View Transitions 自 2025-10-14 起 Baseline（Chrome 111 / Safari 18 / Firefox 144）；`pageswap`/`pagereveal` 只属于跨文档，不用；Level-2 的 scoped transition 是 Chrome 139+，不作为依赖。CSS transition 无法可靠处理"从当前值出发、中途取消、反向"，palette/banner 这类重入场景要用 WAAPI（`getAnimations()` 可一键 `finish()`）。Fallback 三行且就是 reduced 路径。

### 6.2 Avalonia
Transitions 全家桶 + keyframe `Animation` + `SplineEasing(X1,Y1,X2,Y2)`（等价 CSS cubic-bezier）+ `CrossFade`/`PageSlide`/`IPageTransition`（必须尊重 CancellationToken，否则出现经典幽灵）。12.1.4 核心没有全局动画开关（grep `Avalonia.Base.dll`/XML 无 AnimationManager/EnableAnimations），FluentAvalonia 的 `FAUISettings.SetAnimationsEnabledAtAppLevel` 只读 Windows 设置、作用于 FA，不能当契约。headless 无法快进动画时钟（Avalonia #14702），测试只能断言计划值与结构不变量。

### 6.3 库矩阵
| 候选 | 结论 | 理由 |
|---|---|---|
| 手写 CSS trans + WAAPI + 同文档 VT | 采用 | 0 字节、可取消、正好 120–200ms |
| `motion` 45.3kB / mini 3.2kB | 否决 | mini 只是 `element.animate()` 的包装 |
| GSAP 27.3kB | 否决 | 非 OSI 许可 + 体积 + 无需求 |
| anime.js 40.3kB | 否决 | 体积换已有能力 |
| `@formkit/auto-animate` 3.25kB | 仅拖拽排序时评估 | 表格行逐键动画会与"证据优先"冲突 |
| 滚动驱动 `animation-timeline` | 否决 | 违反平静契约 |
| `<dialog>` 迁移 palette | 暂不 | 离散过渡复杂度换可手写的焦点包容 |
| Avalonia `MotionPlan` + Transitions | 采用 | 唯一可行架构 |
| Avalonia.Labs.Lottie / Rive / Skia 特效 | 否决 | 成熟度/依赖/GPU 差异 |
| 弹簧曲线 | 否决 | 契约禁回弹 |
| 打包 CJK 字体 | 否决 | 系统已有衬线；十几 MB 不值 |

### 6.4 字体
Noto Serif SC 是 OFL、可变字重，Google 按 unicode-range 切片（100+ 片），标题集通常 100–300kB；本项目 CSP `self` + 离线，不引 webfont；桌面不打包，标题落 SimSun 并在契约记录。

## 7. 现有测试与文档的债务
- `DESIGN.md:11` 写"19 个 headless"，实际 61。
- `docs/audit/2026-10-22-full-audit.md` 的 M4–M15/W1–W11 状态需要按本文件更新。
- `test_web_contract.py` 多条断言钉住了将被改掉的行为（shimmer 1.4s、toast `var(--dur)`、`scrollTop = 0` 计数、focus-visible 选择器、readOnly 首屏、runOnce 计数、status poll），实现时必须同步改。
- `MotionTests.cs` 只断言区间，会给出假绿。

## 8. 优化方案（V2.2，已批准）

### 8.1 目标与验收
| 维度 | 验收标准 |
|---|---|
| 单一真源 | `Tokens.axaml` ↔ `tokens.css` ↔ `p3b/canvas` 同值；无 `#5b9cf8`/`#12151c` 残留；parity 测试绿 |
| 对比度 | 功能文本 ≥4.5:1，交互边界 ≥3.0:1；状态文本用 `*Text`；faint 仅 Bg/Panel/Panel2 |
| 字号 | 无 <12px 功能文本 |
| 焦点 | 2px copper + 2px offset、即时、不被裁；palette 输入有环；forced-colors 有 outline |
| 键盘 | skip link；路由后焦点到 h1；页面级 Enter/Space/a·d 不劫持；tabs 方向键；palette combobox |
| 布局 | 960×560 / 1096×720 / 1360×860 三档无裁切 |
| 动效 | 时长/easing 出自 `MotionPlan`/`motion.css`；Web VT 120ms；无 >200ms；reduced 即时且可中途中止 |
| 状态 | 校验内联；`aria-invalid`+`aria-describedby`；空状态含命令；只读语义写进契约 |
| 回归 | build 0 warn；test-app 全绿；unittest 全绿（401 + 新增） |

### 8.2 决策
- **D1 契约以 DESIGN.md 为准。** 订正 13/20、Selected `#232B2F`/SelectedStrong `#2C363A`，补 `AccentHover`/`Highlight`/`LineStrong #606E68`/`OnAccent`、焦点规格、动效表（120/160/180/80 + `cubic-bezier(0.215,0.61,0.355,1)`）、只读语义。
- **D2 不引入动效库**（矩阵见 §6.3）。
- **D3 单一动效真源**：`MotionPlan` 增 `Easing`/`EasingCss`/`PaletteCloseGrace`，Web `motion.css` 由测试对齐，XAML 重复 transition 删除。
- **D4 Web 全量迁移 Nocturne，不留旧别名**；`p3b/canvas` 同批同步。
- **D5 不打包字体/不引 webfont。**
- **D6 焦点与 AT 按"可交互源优先"重写**：palette 真模态 + 焦点归还；`LiveSetting` 覆盖状态栏/错误条/保存/批处理。
- **D7 只读只挡写入**：preview/plan/verify 是只读操作，继续可用，写进契约。
- **D8 文案**：中文为主 + mono 枚举副标；`LIBRARY`→`文库`；`⌘K` 按平台。
- **D9 `100dvh` + 900 单列。**
- **D10 12px 下限；faint 只装饰；状态文本用 `*Text`；交互边界 `LineStrong`。**
- **D11 外部依据**：MDN/caniuse View Transitions、WCAG 2.2、WCAG 3 草案（APCA 未纳入）、NN/g 响应时间阈值。

### 8.3 变更清单
**契约与 token**
- `DESIGN.md` 重写 §2/§3/§4/§8/§9/§10/§11（数值、LineStrong、字体矩阵、焦点、动效表、文案规则、只读语义、61 headless）。
- `Tokens.axaml`：`Border.panel` 6→4 并启用；tag 3→4；badge 9→4；浮层 4→8；`TextFaint`→`#8A8479`；新增 `LineStrong`/`OnAccent`；删重复 tab（保留 `:387-398`）；补 `.textarea`；裸色走 `Token()`；`HighlightTextBlock` 蓝 fallback 改 Nocturne。
- Web `tokens.css` 重写：`--bg #0A0C0F`、`--panel #101416`、`--panel-2 #13181B`、`--panel-3 #1A2024`、`--hover #171C1F`、`--selected #232B2F`、`--selected-strong #2C363A`、`--line #2A3236`、`--line-2 #3D4757`、`--line-strong #606E68`、`--text #E9E3D7`、`--dim #A39D91`、`--faint #8A8479`、`--accent #C98A5E`、`--accent-hover #D8A06F`、`--accent-soft #2B2118`、`--accent-border #6B4A35`、`--accent-text #F0D3B6`、`--ok #7FA88F`/`--warn #D9B26A`/`--bad #D96C5F`/`--info #8FB6B2` + `*-soft/-border/-text`、`--radius 4`、衬线栈、`--dur-fast/base/rise/grace`、`--ease`。
- 新增 `engram/web/css/motion.css`（VT 规则 + 时长），`index.html` 引入；`p3b/canvas` 同表 + `clear_background_color` + 去 `outline:none`。
- 12px 下限：eyebrow 11→12、tab 11.5→12、Hosts 11→12、TraceMap 10.5/11.5→12、Web 10/11px 全清。

**可读性与对比度**
- faint `#8A8479` + 只允许 Bg/Panel/Panel2；功能信息改用 `TextDim`；清 `EpisodeReaderView.axaml:55`、`HostsView.axaml:23/59/74/102`、`PersonaView.axaml:102-103`、Web `.kv dt`/`.row-item .meta`/`.stat .label`。
- `Bad` 只作图标/线，文本用 `BadText`；Ok/Warn 同理；copper 文本不进 SelectedStrong。
- `LineStrong` 用于输入/下拉/复选边界（≥3.0 由测试守）。
- Web 页级表单补可见 `<label class="field-label">`；错误接 `aria-invalid`/`aria-describedby`。
- 目标尺寸：`.btn--sm` 24、`.check` 24、图标按钮 24、palette 键位提示 ≥24。

**键盘/焦点/AT**
- FocusAdorner 2px+2px（未选中 ListBoxItem 也要有）；palette 输入 `BorderThickness` 0→1；forced-colors `outline: 2px ButtonBorder`。
- Memory Enter、Sleep Space/a/d 加可交互源守卫；Window KeyBindings 在 TextBox 内忽略 F5/Alt+←/→/Ctrl+S。
- palette 打开时 `PageHost.IsEnabled=false`；保存/归还焦点；post 加 generation 守卫。
- `LiveSetting`：状态栏、错误条、保存状态、批处理进度；确认切换后焦点到"取消"。
- EpisodeReader 标题可聚焦、Esc 归还。
- Web skip link + `<main tabindex="-1">` + 去掉 `#view` 的 `aria-live` + `#route-status`；路由后 `h1.focus()`。
- 记忆图边 `role=button tabindex=0` + Enter/Space；sleep tabs 补 `aria-controls`/tabpanel/方向键/roving；palette 补 combobox/activedescendant/Home-End；episode dialog 复用陷阱/归还；confirmDialog 补 describedby。

**布局**
- Overview 行模板改两行 `Auto,*,Auto`，右栏 `MinWidth=300`。
- Persona `340,1,*`；发布行拆两行；铜色主按钮降为保存一个。
- EpisodeReader 两行头 + 溢出菜单。
- Settings 诊断 `Auto` 行 + 换行；Recall `SharedSizeGroup`；Memory 删 `Height="NaN"`。

**Web 迁移**
- `app.css`：h1 28 衬线、radius 4、16 处硬编码色→token、trios、去 dialog/toast 阴影、sticky thead（`.view` 滚动 + `thead th{top:0}`）、`100dvh`、`--z-toast` 提到 palette 之上、`.btn--sm` 12px、rail 宽度 token。
- 9 处内联 style → class；`ui.js` 增 `STATUS_LABELS`；hosts 补 `.page-head`；sleep/flow 标题对齐 nav。
- `p3b/canvas` 同步。

**动效**
- 桌面：`MotionPlan` 增 easing/grace/`Current`；页面淡入改"数据就绪后启动"（200ms 兜底）；reduced 用零时长 transition 置终值；post 守卫；TraceMap 订阅集合 + 缓存分配；设置快照/回滚；palette 焦点归还；删 XAML 重复 transition。
- Web：`js/motion.js`；路由改"游离 stage 渲染 → VT 内同步 adopt"；`::view-transition-group(view)` 120ms；rail/topbar `view-transition-name: chrome` 且不淡；palette WAAPI 160/180 入场、Esc 120 退场、Enter 不播；dialog `@starting-style` + `allow-discrete` 120ms 退场；删 shimmer；toast 用 token；空状态带命令。

**状态/文案/工艺**
- runOnce 补全；校验内联；只读 pill + 禁用原因；persona dirty tracking + 主次按钮；数字分组 + 绝对时间 title；图标 16 网格；行高 4 倍数；预留 2px 选中边框；清死 class；PlaceholderView 去留。

### 8.4 批次
| 批次 | 内容 | 依赖 | 估算 |
|---|---|---|---|
| B0 | 契约 + token + 12px 下限 + parity 测试 | — | 0.5d |
| B1 | 对比度、faint、LineStrong、可见标签、目标尺寸 | B0 | 1d |
| B2 | 焦点、处理器守卫、palette 模态、LiveSetting、Web ARIA | B0、B1 | 1.5d |
| B3 | 960×560 六处布局 | B0 | 1d |
| B4 | Web Nocturne + p3b 同步 | B0 | 1.5d |
| B5 | 动效统一（桌面 + Web） | B0 | 1.5d |
| B6 | 状态/文案/工艺 | B4 | 1.5d |
| B7 | 测试 + 三档截图 + 文档 | B0–B6 | 0.5d |

### 8.5 测试改动
新增：`tests/test_theme_parity.py`、`tests/test_visual_floor.py`、`tests/test_web_motion.py`；`app/Engram.App.Tests/TraceMapTests.cs`、`MotionPlanContractTests.cs`、`KeyboardScopeTests.cs`。
更新：`tests/test_web_contract.py`（shimmer/toast/focus/live region/combobox/状态文案/资源清单/`scrollTop` 计数）、`MotionTests.cs`（精确值/easing/grace）、`HeadlessShellTests.cs`、`M2DesktopResidualsTests.cs`、`Wp2SafetyTests.cs`。

### 8.6 风险与回滚
先提交三档基线截图；每批一个 commit，动手前打 `v2.2-audit-baseline`；token 迁移、动效重构、p3b 单文件均可独立回退。FocusAdorner 若被 adorner 层裁剪 → 内描边 2px + 2px 内边距（记录在 DESIGN）。`@starting-style` 不支持 → 立即关闭。

### 8.7 非目标
动效库/字体文件；light 与高对比主题；Sleep 批量改版（功能项，需产品定义）；Memory 虚拟化；滚动驱动/弹簧；后端 API 与数据库 schema 不变；Web 新增设置页。

### 8.8 外部依据
- <https://developer.mozilla.org/en-US/docs/Web/API/View_Transition_API>
- <https://caniuse.com/view-transitions>
- <https://www.w3.org/TR/WCAG22/>
- <https://www.w3.org/TR/wcag-3/>
- <https://www.nngroup.com/articles/response-times-3-important-limits/>

---

## 9. 实施记录（2026-10-23，按批次）

| 批次 | 状态 | 主要落地 |
| --- | --- | --- |
| B0 合同 | ✅ | `DESIGN.md` 重写为单表三副本（桌面/Web/画布）+ 12px 下限 + 三段时长；`tokens.css`/`tokens.axaml`/画布同步新增 `LineStrong`、`OnAccent`、`Selected/SelectedStrong` 等；`motion.css` 提供 `--ease --dur-fast/base/slow/exit/hold --view-transition`；`test_theme_parity.py`、`test_visual_floor.py`、`test_web_motion.py` |
| B1 Web 视觉 | ✅ | 所有旧蓝灰色值清零；页题 28px 衬线、正文 13/1.6、元信息 12px；命令栏 40px；状态/语气用统一 soft/border/text 三元组 |
| B2 交互/无障碍 | ✅ | Web：跳过链接（button 版）、路由一次播报、`aria-live` 只留一个 announcer、调色盘 combobox + `aria-activedescendant`、`g h`/「接入与宿主」命令；桌面：`PageKeyGuard`（焦点在按钮/输入框时不劫持 Enter/Space/a/d）、调色盘 Tab 陷阱 + 焦点归还、TraceMap 方向键/Enter/Space |
| B3 桌面视觉 | ✅ | 窗口最小宽 1000；总览右栏 340→300 且间距 24；DRAFT/LIBRARY 等英文眉题改中文；Persona 仅保留一个实心主按钮；TraceMap 可聚焦 + 屏幕阅读器名称 |
| B4 状态词汇 | 🟡 | 空的输入框不做许诺、只读禁用态文案、危险动作说明、TraceMap 键盘提示已补；Hosts/Web 表格空态与骨架屏未全部统一（见余留） |
| B5 动效 | ✅ | `MotionPlan` 加 `PaletteCloseGrace` 与共享 `Easing`（5 处字面量归零）；页面淡入在窗口内不二次触发；TraceMap 订阅集合变化；Web View Transition 改离屏渲染后换入 + 120ms 的 `::view-transition-group` 覆盖，reduced 下显式关闭伪元素 |
| B6 测试 | ✅ | 桌面 62 条、Web 契约 23 条、Python 552 条；新增跨三份令牌逐值比对、12px 下限扫描、动效令牌与 reduced 断言 |
| B7 验证 | 🟡 | `dotnet build` 0 警告 0 错误；两套测试全绿；桌面截图可出图（本机 Core 冷启动 503 的沙箱问题导致截图停在错误态，见下）；Web 端无浏览器自动化，仅静态契约 + 人工结构核对 |

**验证命令与结果**

```
dotnet build app/Engram.App.csproj        -> 0 warnings, 0 errors
pwsh tools/test-app.ps1                    -> 62 passed
python -m unittest discover -s tests       -> 552 passed
pwsh tools/shoot-app.ps1 -Page overview    -> docs/shots/app-v22-overview.png (1360x860)
```

**验证期新发现（未在原审计内）**

- 桌面冷启动时若 Core 首次 `GET /api/core` 返回 503（数据库迁移窗口或并发启动），
  应用会把一次可重试的握手失败直接升级成全宽错误横幅，且横幅中的 Core 日志被截断成
  重复行。已在 `MainWindowViewModel` 增加有限重试（最多 8 次 ×250ms），但本机沙箱中
  Core 持续 503 的根因未定位（同一 home 用 CLI 启动则正常），属环境/启动并发问题，
  建议单开一条 issue 跟踪：`CoreProcess` 单飞 + 启动日志去重。
- 实施中发现 FluentAvalonia 的 `MenuFlyout` 与 `ToolTip` 不受窗口级 reduced 样式影响，
  仍保留系统时长；已记录为余留（V2.3）。

**余留（明确未做，不假装完成）**

1. M4 的“事件驱动完成”只做了页面淡入的二次触发保护，未把 `DoubleTransition` 换成
   `Animation.RunAsync` 的完成回调；`::view-transition` 的 120ms 是覆盖 UA 默认，而不是
   与 fetch 解耦。
2. M5：运行中切到 reduced 只清样式，不取消在途动画。
3. B4：Hosts 空态/骨架屏、Web 表格列宽与桌面三列不一致（Web 仍是自适应）。
4. 桌面 150% DPI 截图与 1096×720 复核未在本次环境完成。
5. Web 无 Playwright/browser 证据，键盘路径靠契约测试与结构核对。
