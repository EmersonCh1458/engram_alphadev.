# Engram 设计契约

本文件覆盖两个界面：

- **Web 控制台**：`engram/web/`，由 `python -m engram serve` 提供；
- **桌面 App**：`app/`，Avalonia 12.1.4 + .NET 10，原生窗口，不嵌 WebView。

**桌面 V2（Nocturne）从本文件开始生效；Web 控制台仍沿用上一版 token，等 Web 迁移后再同步。** 两者共享的只有“证据优先、显式保存、不放假数据”三条产品原则。

## 1. 桌面 V2 的主题

不是深色 SaaS，不是 AI 网络图。场景是夜里在工位上“窥一眼”记忆：暖墨底、骨白字、铜色交互，衬线只出现在标题和引文，图只在需要时展开。

## 2. Token

```
Bg         #0A0C0F   页面底色
Panel      #101416   侧栏 / 面板
Panel2     #13181B   输入框 / 内嵌面板
Panel3     #1A2024   浮起面
Hover      #171C1F   悬停
Selected   #171C1F   选中底
SelectedStrong #1B211E 列表选中底
Line       #2A3236   1px 分隔
Line2      #3D4757   悬停边框
Text       #E9E3D7   正文（对 Bg ≈ 13:1）
TextDim    #A39D91   元信息（≈ 6:1）
TextFaint  #6E6A62   仅禁用/装饰
Accent     #C98A5E   铜色：主操作 / 选中 / 焦点
AccentSoft #2B2118
AccentBorder #6B4A35
AccentText #F0D3B6
Ok         #7FA88F   稳定 / current
Warn       #D9B26A   draft / perception
Bad        #D96C5F   矛盾 / 危险
Info       #8FB6B2   次要信息
```

- 铜色只做交互；moss/gold/coral 只做语义；不拿品牌色填大面积背景。
- 状态：draft=`Warn`、current/validated=`Ok`、disputed=`Bad`、失效/遗忘=`TextFaint`。
- 类型只用 2px 色条/点，不做大面积上色：experience=moss、lesson/skill=ice、claim=gold、persona=bone、其他=dim。

## 3. 字体与字号

- 显示/页面标题：`Noto Serif SC`，28px / 34 行高；缺失时回退 `Source Han Serif SC / Songti SC / SimSun / Georgia`。V2 不打包全量 CJK 字体。
- UI：`Microsoft YaHei UI`，13.5px / 1.6；区块 14.5px / 600；按钮 12.5px。
- 元信息 / 技术标签：12px；ID / 引文 / 路径 / JSON：`Cascadia Mono` 12px。
- **信息文本下限 12px**；不再使用 10.5/11px 承载行号、快捷键或元信息。`TextFaint` 只做装饰/禁用。
- 页面标题只出现一次；命令栏只放位置/命令，不重复页面标题。

## 4. 间距与形状

- 间距 4 / 8 / 12 / 16 / 24 / 32。
- 控件圆角 4px；浮层 8px；不在每个元素上加阴影；只有 palette 用阴影。
- 分隔用 1px `Line`；列表用行/线，不做卡片墙。
- 一屏最多一个铜色填充主操作。

## 5. 窗口与 Shell

- Windows-first：原生 caption + DWM 深色标题栏；不画假标题栏，不套 macOS 材料。
- 窗口：默认 1360×860；最小 **960×560**；启动时 clamp 到当前工作区；保存/恢复 size/position/maximized 到 `%LOCALAPPDATA%\Engram\window.json`。125% DPI 目标可放；150% 放 V2.1。
- 40px 命令栏：后退/前进、`工作台` 位置、搜索/Palette、待裁决、刷新、溢出。
- 200px 左侧 rail：品牌 + 工作台/整理/系统三组；选中为 2px 铜色左线 + `SelectedStrong`。
- 26px 状态栏：连接 + 一条 transient message。
- 页面内容自带头部：标题 28px 衬线 + 一行 deck；页面自己拥有工具栏，Shell 不重复标题。

## 6. 页面契约

### 总览（Today）

- 标题「总览」；deck 为真实计数；右侧更新时间。
- 左栏：待裁决（最多 3 条）+ 最近编年（最多 12 条）。
- 右栏：**昨夜 Night Report**（连上了什么 / 注意到了什么 / 还没解决 / 0 edges written）+ `LIBRARY` 类型/状态计数。
- 删除“构成”条和“上次睡眠 job 表”；待裁决点击进睡眠，最近编年点击进记忆。

### 记忆（Memory Spine）

- 标题「记忆」；工具栏：搜索、类型/状态/宿主、隐藏失效、刷新。
- 左侧是**虚拟化 Spine ListBox**，不是 TableView：时间（mono）、类型、标题、宿主、状态；行高 38；选中为 2px 铜色左线 + `SelectedStrong`。
- 右侧 Inspector：衬线标题、类型/状态、**Trace Map**、字段、证据引文、原文入口、1 跳关联、原始 JSON。
- `j/k` 移动、`/` 搜索、`Enter` 打开首条证据；`FocusDefault` 聚焦 `SpineList`。
- 旧 TableView 在 V2.0 退役；密集表（列宽/排序）V2.1 再以自定义样式回归，不用 Fluent 系统蓝。

### Trace Map（V2 唯一的图）

- Inspector 内 218px 高：中心当前节点；内环证据 episode（金色虚线）；外环 1 跳语义邻居（moss 实线）。
- 没有语义边时只画证据来源，文案 `0 stored connections · N 条证据`；不伪造边、不画全屏星图。
- 点击证据打开 reader；点击邻居跳到该记忆；关联列表保留为可访问替代。
- 只用 Avalonia Canvas/Path/Ellipse；节点 ≤15，不需要图库。

### 睡眠（Night）

- 标题「睡眠」；顶部 **Night Report 带**：昨夜 + run meta；三列「连上了什么 / 注意到了什么 / 还没解决」；右上 `0 edges written · 裁决只记录决定，不写语义边`。
- 左：待裁决/历史、kind/DRAFT 筛选、多选；右：提案详情；底部**唯一操作条**跨两栏。
- 操作条 mode：single（通过 a / 拒绝 d）/ batch（通过选中 / 拒绝选中）/ confirm（确认前零写）/ history（只读）/ empty。
- 有勾选时 `a/d`、鼠标单条按钮都只打开批量确认；确认中冻结勾选/筛选/`Space`；ID 快照；确认后逐条调用，部分失败逐条报错。
- 历史按 approved/denied 只读；行尾 decided_by/at；不复用可操作按钮。
- 不做假撤销、不写“已合并”；通过只是 approved。

### 设置

- 标题「设置」；内容居中 max 900，两栏表单（220 标签 + 控件 + 说明）；sticky 保存条。
- 显式 `保存（Ctrl+S）`；`没有未保存的更改 / 未保存的更改 · n 项`；`publish/advanced` 原样回写。
- 主题/密度只读事实；动效是真开关；诊断区只读 Core/路径/schema/大小/只读。
- `capture.*`、`sleep.*` 只写 settings.json，桌面版不执行捕获/不调度睡眠；必须明示。

### 人格 / 接入

- V2.0 只做安静的空态：V2.1 标签、一句话、当前可用 CLI 命令、Web 替代路径。
- 不放假数据、假开关或“即将上线”装饰；真实页面 V2.1。

## 7. 状态

- 加载：行内「载入中…」或骨架行；空态：一句为什么空 + 一条可执行命令。
- 错误：靠近对象的 inline banner + 重试；不用 toast/alert。
- 列表：default / hover / selected / keyboard-focus 可区分；selected 不是 accent 填充。
- 按钮：default / hover / pressed / focus-visible / disabled；禁用必须可见原因（文案或 tooltip）。
- 窗口 125%：不横向截断；列表/详情各自滚动；Spine 行和 Night Report 在 1096×720 实测。

## 8. 动效

- 120–200ms；页面淡入 120ms、Palette 进入（opacity 160ms + 上移 180ms）、Palette 退出
  opacity 120ms 后隐藏、Trace Map 淡入 180ms、列表 hover/选中过渡 120ms。
- 关闭时先取消命中测试，再等淡出结束隐藏；不允许「opacity=0 但仍吃掉整窗点击」。
- reduced：页面、Palette、Trace Map 全部直接置位（无过渡），列表过渡被样式关闭；
  不做「更短的淡入」。Windows「显示动画」与应用内 `appearance.motion` 都生效，切换
  立即作用到已存在控件；启动时先读设置再显示首屏。
- 不做呼吸、粒子、glow、grain、hull、逐条弹跳。
- 动效验证：`app/Engram.App.Tests/MotionTests.cs` 用「计划值 + headless 结构断言」覆盖
  正常/reduced、页面、Palette 进出、TraceMap、列表过渡；时间轴只保留 1 条宽松 smoke，
  不做像素差。

## 9. 键盘

- `Ctrl+K` Palette；`/` 搜索；`j/k` 列表；`Enter` 打开；`Esc` 关闭浮层/reader，或取消批量确认。
- 睡眠 `a` 通过 / `d` 拒绝；有勾选时请求批量确认；`Space` 勾选当前；确认中 `Space` 不改变勾选。
- `Alt+←/→` 后退/前进；`F5` 刷新；`Ctrl+S` 保存。
- 页面切换后焦点进入列表/查询框；`ContentControl.Content` 是 VM，不能当焦点目标。

## 10. 可访问性与安全

- 正文对比度 ≥ 4.5:1；焦点环 2px 铜色 + 2px offset。
- 所有数据用文本节点/控件渲染，不用数据拼 HTML。
- 写操作要求 token；sidecar 只绑 127.0.0.1。
- 真实 `~/.engram` 不被写；所有写操作只在 `.engram/ui-*` 副本上验证。
- 0 边是事实：Trace Map 明说 evidence only；Night Report 明说 0 edges written；不把 proposed 画成 stored。

## 11. 验证契约

- `dotnet build app/Engram.App.csproj -c Debug` / `-c Release`：0 warning / 0 error。
- `pwsh -NoProfile -File tools/test-app.ps1`：19 条 headless 测试通过（含 P0 批量范围、Space 冻结、NightReport、WindowPlacement、Spine 焦点）。
- `python -m unittest discover -s tests`：401 tests 保持通过（Core 未改）。
- 截图：`tools/shoot-app.ps1`，真实窗口 PrintWindow；1360×860 + 1096×720 + 实际 125%。
- P0 证据：`tools/prove-batch-v2.ps1` 在副本上证明「确认前 0 写；确认后恰好 1 条 approved」。
- 仍为反射绑定；构建通过不等于所有绑定路径有效，截图 + headless 测试是运行时验证。
