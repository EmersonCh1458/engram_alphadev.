# Engram 设计契约

本文件覆盖两个界面：

- **Web 控制台**：`engram/web/`，由 `python -m engram serve` 提供；
- **桌面 App**：`app/`，Avalonia 12.1.4 + .NET 10，原生窗口，不嵌 WebView。

**两侧共用两套命名主题（V2.3 起）：Nocturne 深色（默认）与 Daylight 浅色。** 每套主题 33 个颜色 token；实现分别为 `app/Styles/Tokens.axaml`（Dark/Light ThemeDictionaries）与 `engram/web/css/tokens.css`（`:root` / `:root[data-theme="light"]`），`p3b/canvas/index.html` 是流程页 iframe 的第三份拷贝，必须逐值一致，由 `tests/test_theme_parity.py` 守，浅色对比度由 `tests/test_theme_contrast.py` 用数学验证。共享的产品原则只有三条：证据优先、显式保存、不放假数据。

## 1. 主题

不是深色 SaaS，不是 AI 网络图。场景是夜里在工位上“窥一眼”记忆：暖墨底、骨白字、铜色交互，衬线只出现在标题和引文，图只在需要时展开。Web 控制台与桌面同调，不保留旧的蓝灰皮肤。

**Daylight（浅色）**：暖纸底、深墨字、同一铜色交互。浅色不是“把深色反相”：背景与浮层的层次关系保持不变，抬升面更亮、`Panel3` 从浮起面变为凹槽底；语义色改用深一档的 `Ok/Warn/Bad` 与对应 `*Text`。切换入口：桌面 `设置 → 外观 → 主题`（预览，保存生效），Web 顶栏按钮与命令面板（`深色 / 浅色 / 跟随系统`，按浏览器记忆）。默认仍是 Nocturne。

## 2. Token

<!-- BEGIN GENERATED TOKENS:design -->
```
Bg            #0A0C0F   页面底色
Panel         #141A1E   侧栏 / 面板
Panel2        #1B2228   输入框 / 内嵌面板
Panel3        #222B31   浮起面
Hover         #1E252B   悬停
Selected      #26303A   选中底（悬停已与选中区分）
SelectedStrong #2C3740  列表 / 导航选中底
Line          #2C353B   1px 分隔
Line2         #3D4757   悬停边框
LineStrong    #606E68   交互边界（输入框 / 下拉 / 复选，≥3:1）
Text          #E9E3D7   正文（对 Bg 15.3:1）
TextDim       #A39D91   元信息（7.3:1；选中面 5.0、Strong 4.5）
TextFaint     #918B80   仅装饰 / 禁用（Bg 5.8 / Panel 5.2 / Panel2 4.8）
Accent        #C98A5E   铜色：主操作 / 选中 / 焦点
AccentHover   #D8A06F
AccentSoft    #2B2118
AccentBorder  #6B4A35
AccentText    #F0D3B6
OnAccent      #1A120B   铜底上的文字
Ok            #7FA88F   稳定 / current
OkText        #BFDCCB
OkSoft        #17231D
OkBorder      #355345
Warn          #D9B26A   draft / perception
WarnText      #F0D29A
WarnSoft      #2A2417
WarnBorder    #5D4A24
Bad           #D96C5F   矛盾 / 危险
BadText       #F2B7B1
BadSoft       #2E1B19
BadBorder     #5A2F2C
Info          #8FB6B2   次要信息
Highlight     #2A241C   命中高亮底
```
<!-- END GENERATED TOKENS:design -->

- 铜色只做交互；moss/gold/coral 只做语义；不拿品牌色填大面积背景。
- 状态：draft=`Warn`、current/validated=`Ok`、disputed=`Bad`、失效/遗忘=`TextFaint`。
- 类型只用 2px 色条/点，不做大面积上色：experience=moss、lesson/skill=ice、claim=gold、persona=bone、其他=dim。
- **状态色分两种用途**：`Ok/Warn/Bad/Accent` 只用于图标、点、线、边、条；文字永远用 `OkText/WarnText/BadText/AccentText`（或在 ≥4.5:1 的面上用 `Accent`）。铜色文字不得落在 `SelectedStrong`（4.21:1）。
- **TextFaint 只允许出现在 `Bg/Panel/Panel2`**（4.8–5.8:1），不得用于 `Panel3`（4.3）或任何选中面；功能信息一律 `TextDim`。
- **表面阶梯（V3.0）**：`Bg` 是画布的「缺席」，`Panel → Panel2 → Panel3` 每级亮度差肉眼可辨（相邻对比 1.09–1.12），`Hover` 落在 `Panel2/Panel3` 之间，`Selected/SelectedStrong` 比面板亮一档（1.31/1.10）；层次只靠色阶，不靠阴影。
- **浅色主题（Daylight）** 用同一组 33 个键：表面顺序 `Bg #F2EDE3 → Panel #FAF7F0 → Panel2 #FFFFFF`，`Panel3 #E7E0D0` 是凹槽底；`Text #221E18`（对 Bg 14.2:1）、`TextDim #524A3C`（7.5）、`TextFaint #6F6757`（Bg 4.8 / Panel 5.2 / Panel2 5.6，仍只允许这三个面）；`Accent #955226`（对 Bg 8.0、对 Panel2 7.3，作非文本边界 ≥3:1）、`AccentText #7A4118`。`Accent` 仍不得作为 `SelectedStrong` 上的文字（浅色 3.2:1）。`Line` 在 `Panel3` 只有 1.41:1，凹槽面用 `Line2`（1.58）。

## 3. 字体与字号

- 显示/页面标题：`Noto Serif SC`，28px / 34 行高；缺失时回退 `Source Han Serif SC / Songti SC / SimSun / Georgia`。不打包全量 CJK 字体，也不引 webfont（离线 + CSP `self`）。
- UI：`Microsoft YaHei UI`，**13px / 20 行高**；区块标题 14px / 600；按钮 12.5px。
- **字阶无断崖（V3.0）**：28 衬线页题 → **20 衬线面板大标题（`--fs-title` / 26 行高，记忆 Inspector、睡眠详情等页内大标题）** → 14/600 区块 → 13 正文 → 12 元信息；相邻级差 ≥2px 或一档字重，28→13 之间不允许直接跳。
- 元信息 / 技术标签：12px；ID / 引文 / 路径 / JSON：`Cascadia Mono` 12px。
- **信息文本下限 12px**；不使用 10.5/11px 承载行号、快捷键或元信息。节标题（eyebrow）也是 12px。
- Web 与桌面同字号表；Web 标题用同一衬线回退栈。
- 页面标题只出现一次；命令栏只放位置/命令，不重复页面标题。

## 4. 间距与形状

- 间距 4 / 8 / 12 / 16 / 24 / 32。
- 控件圆角 4px；浮层 8px；tag 与 badge 4px；不在每个元素上加阴影；只有 palette 用阴影。
- 分隔用 1px `Line`；列表用行/线，不做卡片墙。
- 一屏最多一个铜色填充主操作。
- 行高取 4 的倍数（52 / 56 / 38 等），同一列表内一致。

## 5. 窗口与 Shell

- Windows-first：原生 caption + DWM 标题栏跟随主题（Nocturne 深色 / Daylight 浅色，DWM 失败回退 immersive dark）；不画假标题栏，不套 macOS 材料。
- 窗口：默认 1360×860；最小 **960×560**；启动时 clamp 到当前工作区；保存/恢复 size/position/maximized 到 `%LOCALAPPDATA%\Engram\window.json`。125% DPI 目标可放；150% 随 V2.2 验证。
- 40px 命令栏：`工作台` 位置、搜索/Palette、待裁决、刷新、溢出。**V3.0 起不放后退/前进按钮**：导航是固定页面表而不是任意历史栈，那两个按钮大部分时间禁用却占据视线第一个落点；`Alt+←/→` 仍可走历史（行为不变，只是不再常驻占用 prime chrome）。
- 200px 左侧 rail：品牌 + 工作台/整理/系统三组；选中为 2px 铜色左线 + `SelectedStrong`。
- 26px 状态栏：连接 + 一条 transient message（变化时播报）。
- 页面内容自带头部：标题 28px 衬线 + 一行 deck；页面自己拥有工具栏，Shell 不重复标题。

## 6. 页面契约

### 总览（Today）

- 标题「总览」；deck 为真实计数；右侧更新时间。
- 左栏：待裁决（最多 3 条）+ 最近编年（最多 12 条）。
- 右栏：**昨夜 Night Report**（连上了什么 / 注意到了什么 / 还没解决 / 0 edges written）+ `文库` 类型/状态计数。
- 删除“构成”条和“上次睡眠 job 表”；待裁决点击进睡眠，最近编年点击进记忆。
- 960×560 时左栏行不挤压标题：行模板为两行（类型胶囊 / 标题 / 时间），右栏 `MinWidth=300`。

### 记忆（Memory Spine）

- 标题「记忆」；工具栏：搜索、类型/状态/宿主、隐藏失效、刷新。
- 左侧是**虚拟化 Spine ListBox**，不是 TableView：时间（mono）、类型、标题、宿主、状态；行高 38；选中为 2px 铜色左线 + `SelectedStrong`。
- 时间列 ≥84px 且 `NoWrap`：`MM-dd HH:mm` 要么完整显示，要么整列按同一规则省略——不允许出现「10-31 20」这种把分钟吃掉的裁切。
- 标题列是唯一的 `*` 列，单行 + 省略号；行容器必须撑满列宽（Fluent `Button` 默认 `HorizontalAlignment=Left` 会让 `*` 列退化成 `Auto`，列就参差了）。
- 右侧 Inspector：衬线标题、类型/状态、**Trace Map**、字段、证据引文、原文入口、1 跳关联、原始 JSON。
- Inspector 的标题是**面板级**标题（20/26 衬线，`TextBlock.title`），不是页面级 28/34；最多两行后省略，长标题不得把面板撑成三行大字。
- 列表的状态列显示中文词（`Display.StatusLabel`），原始枚举进 `ToolTip`——与 §7 的双标口径一致。
- `j/k` 移动、`/` 搜索、`Enter` 打开首条证据；`FocusDefault` 聚焦 `SpineList`。
- 旧 TableView 在 V2.0 退役；密集表（列宽/排序）V2.1 再以自定义样式回归，不用 Fluent 系统蓝。

### Trace Map（唯一的图）

- Inspector 内 218px 高：中心当前节点；内环证据 episode（金色虚线）；外环 1 跳语义邻居（moss 实线）。
- 没有语义边时只画证据来源，文案 `0 stored connections · N 条证据`；不伪造边、不画全屏星图。
- 点击证据打开 reader；点击邻居跳到该记忆；关联列表保留为可访问替代。
- 只用 Avalonia Canvas/Path/Ellipse；节点 ≤15，不需要图库。
- 节点/边变化（包括集合原地变更）必须重绘并重播 180ms 淡入；标签 ≥12px 且不裁切。

### 睡眠（Night）

- 标题「睡眠」；顶部 **Night Report 带**：昨夜 + run meta；三列「连上了什么 / 注意到了什么 / 还没解决」；右上 `0 edges written · 裁决只记录决定，不写语义边`。
- 「提案」页顶部只留**一条紧凑报告带**（`run … · status · 扫描 n · 改动 n · 提案 n · 复核未过 n 条`），完整三列带只出现在「晨报」页。三列带约 380px 高，在 1360×860 下会把唯一的操作条挤到首屏之外，于是队列看不见任何可执行动作；紧凑带（约 56px）让队列、筛选、详情、操作条同时落在一屏内。
- 左：待裁决/历史、kind/DRAFT 筛选、多选；右：提案详情；底部**唯一操作条**跨两栏。
- 队列与详情必须落在不同的表面上：队列行用 `Panel2` 底 + `Line` 分隔，详情面用 `Panel`，否则两栏看起来是一块布。
- 操作条的构图是「左说明、右按钮」，说明是一行 `TextDim` 12px 的事实陈述（例如「通过=记录裁决，不改节点，不合并」），**不居中**——居中的长句会同时压住左右两个按钮的视觉重量。
- 待裁决详情头部的状态同样走双标（`已接受 accepted`），不打印裸枚举；筛选里的 `DRAFT` 复选框写作「仅草稿」，枚举值留 12px mono 尾注。
- 裁决动作是这个应用的**签名时刻**：通过后该行左移 8px 淡出（180ms）+ 头部计数滚动到新值（200ms），用 §8 的签名曲线；reduced-motion 下直接置位，不做位移。
- 操作条 mode：single（通过 a / 拒绝 d）/ batch（通过选中 / 拒绝选中）/ confirm（确认前零写）/ history（只读）/ empty。
- 有勾选时 `a/d`、鼠标单条按钮都只打开批量确认；确认中冻结勾选/筛选/`Space`；ID 快照；确认后逐条调用，部分失败逐条报错。
- 历史按 approved/denied 只读；行尾 decided_by/at；不复用可操作按钮。
- 不做假撤销、不写“已合并”；通过只是 approved。

### 设置

- 标题「设置」；内容居中 max 900，两栏表单（220 标签 + 控件 + 说明）；sticky 保存条。
- 显式 `保存（Ctrl+S）`；`没有未保存的更改 / 未保存的更改 · n 项`；`publish/advanced` 原样回写。
- 主题是真开关（深色 Nocturne / 浅色 Daylight）；密度仍是只读事实；诊断区只读。
- 主题与动效开关都是**预览**：离开页面未保存则回滚到已保存值；文案必须说清楚。
- `capture.*`、`sleep.*` 只写 settings.json，桌面版不执行捕获/不调度睡眠；必须明示。

### 检索（Recall）

- 左：查询框（`/` 聚焦）+ 范围与上限控件；结果按分数降序，行高 38 与记忆 Spine 同节奏。
- 首屏（还没有 `q`）是一块**实体空态面板**：标题「还没有查询」+ 一句「召回是词法的」解释 + 三条可直接点的示例查询；不渲染结果骨架，也不把两句散文摆在画布正中。
- 右：选中结果的正文、来源 host、分数条；无命中时给一句为什么空 + 一条可执行命令（放宽上限/换词）。
- 有 `q` 时写回 `#/recall?q=…`（`replaceState`，不新增历史）；换查询是取数，不是导航。

### 模型（Models）

- 只读诊断页：扫描根目录 → 角色映射表 → 异常项 → 迁移计划与进度；写操作只有「保存设置」和「执行迁移」。
- 迁移是长任务：进度用 live region 播报，失败逐条列出文件与原因，不吞错、不假装完成。
- 根目录来自设置；没有设置时给占位提示与「去设置」，不硬编码盘符。

### 人格 / 接入

- 人格：渲染当前人格、目标预览、计划与确认写出；保存是唯一铜色主操作，启用/写入为次操作；有未保存改动时离开要确认。
- 接入：宿主矩阵、检测证据、受管文件、可复制命令；入口出现在 Palette 与 `g h`。
- 不放假数据、假开关或“即将上线”装饰。

## 7. 状态与语义

- 加载：行内「载入中…」或骨架行；空态：一句为什么空 + 一条可执行命令。
- 错误：靠近对象的 inline banner + 重试；不用 toast/alert。toast 只报动作结果。
- 列表：default / hover / selected / keyboard-focus 可区分；selected 不是 accent 填充；未选中的行也要有焦点视觉。
- 按钮：default / hover / pressed / focus-visible / disabled；禁用必须可见原因（文案或 tooltip）。
- 状态枚举显示为「中文 + mono 枚举」双标（`已接受 accepted`），原始值进 `title` 与复制内容。
- 提案/节点的标题若**本身就是节点 id**（≥12 字符、只含 `a-z0-9_`、含下划线），两端一律显示「未命名提案」，原文进 `title`；web `js/ui.js` 的 `subjectTitle()` 与桌面 `Display.ProposalTitle` 是同一条规则。宁可承认没有标题，也不把 id 拆成几行当句子读。
- **只读语义**：只读模式只阻止写入。`preview` / `plan` / `verify` 不写盘，继续可用；UI 说明为什么可用，而不是把按钮藏起来。
- 窗口 125%：不横向截断；列表/详情各自滚动；Spine 行和 Night Report 在 1096×720 实测；960×560 不裁切。

## 8. 动效

- 预算 **80–240ms**（V3.0，替代旧 120–200ms），按三类分配：
  - **反馈**（输入必须 100ms 内被看见）：按压 `--dur-press` 80ms（scale 0.98 回弹）；列表 hover/选中 120ms；焦点环即时切换。
  - **入场**（140–180ms）：页面入场 `--dur-enter` 140ms（上移 4px + 淡入），分区间错峰 `--dur-stagger` 24ms（最多 3 拍）；Palette 进入 opacity 160ms + 上移 180ms；Trace Map 淡入 180ms；页面淡入/View Transition 120ms。
  - **签名**（≤240ms，全站只两处）：① Trace Map 画入 `--dur-signature` 220ms——环用 stroke-dashoffset 画入、节点 30ms 错峰落位；② 睡眠裁决行飞离——平移 8px + 淡出 `--dur-slow` 180ms，待裁决计数滚动 `--dur-count` 200ms。
- 退出：Palette 与对话框 120ms（关闭后 80ms 宽限再隐藏）；主题切换只做表面色 `--dur-theme` 200ms 交叉淡化，文字与边框立即切换，不重渲染路由。
- 曲线：默认 `cubic-bezier(0.215, 0.61, 0.355, 1)`（Avalonia `CubicEaseOut`），桌面与 Web 同一条；签名曲线 `cubic-bezier(0.34, 1.3, 0.64, 1)`（轻微过冲）**只允许出现在 Trace Map 画入与裁决飞离两处**，其余任何元素不得使用。
- **单一真源**：桌面 `app/Services/MotionPlan.cs` 的 `Current`；Web `engram/web/css/motion.css`。测试对齐两侧（`tests/test_web_motion.py`），XAML 不重复声明时长。
- 关闭时先取消命中测试，再等淡出结束隐藏；不允许「opacity=0 但仍吃掉整窗点击」。
- Palette 面板与对话框的退出都只有 120ms：对话框淡出 120ms 后 `close()`；Web Palette 关闭同样 120ms，减少动态时直接移除。
- Web 视图切换用同文档 View Transitions：数据等待期间旧页面保持可见，回调内只做同步 adopt；过渡时长 120ms，不用 UA 默认 250ms；`rail/topbar` 不参与淡化。
- reduced：全部时长归零（页面、Palette、Trace Map、按压、入场、错峰、签名、计数滚动、主题淡化一律直接置终值，无过渡），列表过渡被样式关闭（`transition-property: none`）；不做「更短的淡入」。Windows「显示动画」与应用内 `appearance.motion` 都生效，切换立即作用到已存在控件（含进行中的过渡，立即置终值）；启动时先读设置再显示首屏。
- 不做呼吸、粒子、glow、grain、hull、逐条弹跳、滚动驱动；过冲仅限上面那一条签名曲线，不引入物理弹簧与手势速度追踪。
- 动效验证：`app/Engram.App.Tests/MotionTests.cs` 用「精确值 + headless 结构断言」覆盖正常/reduced、页面、Palette 进出、TraceMap、列表过渡；时间轴只保留 1 条宽松 smoke，不做像素差。

## 9. 键盘

- 桌面：`Ctrl+K` Palette；`/` 搜索；`j/k` 列表；`Enter` 打开；`Esc` 关闭浮层/reader，或取消批量确认；睡眠 `a` 通过 / `d` 拒绝；`Space` 勾选当前；`Alt+←/→` 后退/前进；`F5` 刷新；`Ctrl+S` 保存。
- 单键与功能键只在焦点不在文本输入时生效；`Ctrl+K` 全局可用。
- Web：`Ctrl/⌘+K`、`/`、`Enter`、`Esc`、方向键；不承诺 `Space` 勾选、`Ctrl+S`、`F5`。
- 页面切换后焦点进入页标题或首个可操作控件；`ContentControl.Content` 是 VM，不能当焦点目标。
- Palette 打开时页面不参与焦点；关闭后焦点归还调用者。

## 10. 可访问性与安全

- 文本对比度 ≥ 4.5:1；`TextFaint` 只装饰且只在浅面（见 §2）；状态文本用 `*Text` 变体。
- 交互边界（输入框 / 下拉 / 复选）≥ 3:1，用 `LineStrong`。
- 焦点环 2px 铜色 + 2px offset，显示在**所有**可聚焦控件上（含未选中列表项、palette 输入），不被容器裁剪；强制色模式用系统 outline。
- 状态变化用 live region 播报（状态栏、错误条、保存结果、批处理进度），只播报变化，不用整块 `aria-live`。
- Web：提供 skip link；路由切换后焦点移到页标题；表格行、tabs、palette 结果、图边都可键盘操作并有正确 ARIA。
- 所有数据用文本节点/控件渲染，不用数据拼 HTML。
- 写操作要求 token；sidecar 只绑 127.0.0.1。
- 真实 `~/.engram` 不被写；所有写操作只在 `.engram/ui-*` 副本上验证。
- 0 边是事实：Trace Map 明说 evidence only；Night Report 明说 0 edges written；不把 proposed 画成 stored。

## 11. 验证契约

- `dotnet build app/Engram.App.csproj -c Debug` / `-c Release`：0 warning / 0 error。
- `pwsh -NoProfile -File tools/test-app.ps1`：105 条 headless 测试通过（含 MotionTests、ThemeBrushTests、TraceMap、M2 残留、WP2 安全、WindowPlacement、每个页面的 VM）。
- `python -m unittest discover -s tests`：694 tests 通过，含双主题逐值一致性、token/图标生成物未漂移、浅色对比度数学、视觉下限、Web 页面契约与 Web 动效对齐。
- `python tools/gen_tokens.py --check` / `python tools/gen_icons.py --check`：生成物与源一致（也已并入上面的测试套件）。
- 截图：`tools/shoot-app.ps1`，真实窗口 PrintWindow；1360×860 + 1096×720 + 960×560 + 实际 125%。
- P0 证据：`tools/prove-batch-v2.ps1` 在副本上证明「确认前 0 写；确认后恰好 1 条 approved」。
- 仍为反射绑定；构建通过不等于所有绑定路径有效，截图 + headless 测试是运行时验证。

## 12. V2.2 变更记录（2026-10-23）

- **单一令牌表**：两端与画布同色；`tests/test_theme_parity.py` 逐值比对，旧蓝灰调色板被列为禁止值。
- **字号下限 12px**：桌面与 Web 的信息文字不得小于 12px，`tests/test_visual_floor.py` 守。
- **字体层级**：Web 页题改为 28px 衬线（与桌面一致的标题气质），正文 13px/1.6，元信息 12px。
- **可访问性**：全站 2px 焦点环 + 2px 偏移；Web 增加跳过链接、每次路由一次 `aria-live` 播报、
  命令面板 combobox/`aria-activedescendant`；桌面补页面级按键守卫（焦点在按钮/输入框时不劫持
  Enter/Space）与命令面板 Tab 陷阱 + 焦点归还。
- **动效**：`MotionPlan` 是唯一时间表（含 80ms 关闭保持与共享缓动）；页面淡入在淡入窗口内不二次触发；
  TraceMap 订阅节点集合变化。Web 的 View Transition 改为离屏渲染后换入，时长对齐 120ms，
  减少动态时显式关闭 `::view-transition-*`。
- **测试**：`test_web_contract` 23 条、桌面 62 条、Python 552 条；构建 0 警告。

## 13. V2.3 变更记录（2026-10-24）

- **第二主题 Daylight**：`Tokens.axaml` 改为 Dark/Light `ThemeDictionaries`，`tokens.css` 增加 `:root[data-theme="light"]`，画布同步浅色块；33 个键与深色逐项对应，深色值零改动（`test_theme_parity` 快照守）。
- **主题切换**：桌面 `ThemeService` + 设置页预览/保存/离开回滚，DWM 标题栏随主题；Web 顶栏按钮与命令面板（深色/浅色/跟随系统），`theme-boot.js` 在首张样式表前解析，避免闪色；切换只换属性，不重渲染路由。
- **浅色无障碍**：`test_theme_contrast` 以 WCAG 公式验证正文 ≥7、`TextDim`/`TextFaint` ≥4.5、语义文本 ≥4.5、边界 ≥3；浅色块与深色块不得有同值 token。
- **动效补齐**：Web Palette 进入/退出、对话框退出、toast 暂停/关闭/上限、列表 120ms、`rail/topbar` 不参与淡化、View Transition 抛错不再误伤页面；桌面 reduced 立即终止进行中的页面淡入与 Palette 关闭。
- **契约测试**：`test_web_contract` 增主题注入/启动脚本/画布消息；`test_serve` 覆盖 `data-theme` 注入；桌面 `ThemeTests` 6 条。

## 14. V2.4 变更记录（2026-11-10）

- **Token 单一源**：`design/tokens.dtcg.json`（W3C DTCG）为唯一来源，`tools/gen_tokens.py` 生成
  `tokens.css` / `Tokens.axaml` / 画布 `<style>` / 本文件 §2 表格；marker 之外逐字节不变，
  `--check` 进测试。三端既有差异（画布 24 色、各端几何子集、字体栈写法）按白名单保留而非补齐。
  详见 [ADR 0003](docs/adr/0003-token-single-source.md)。
- **图标单一源**：`design/icons/lucide/*.svg`（ISC）经 `tools/gen_icons.py` 生成 Web sprite 与
  Avalonia `StreamGeometry`；几何逐 token 校验（Avalonia 渲染期才解析 path data，编译期抓不到）。
- **页面契约补齐**：总览收敛到 ≤3 条待裁决并补 Night Report 与文库计数；记忆 Spine 改为 38px
  定高窗口虚拟化（`role=grid` + `aria-rowcount`/`rowindex` + roving tabindex）、Inspector 补
  Trace Map 与原始 JSON；睡眠改为双栏工作台 + 跨栏底部唯一操作条（多选、批量确认冻结、逐条
  提交、部分失败逐行报错）；人格页唯一铜色主操作 + 未保存离开确认；新增 §6「检索」「模型」两页契约。
- **公共件抽取**：Web 增 `statusBadge` / `disableAll` / `guardCurrent` / `makeSequencer` / `runAction`，
  三套状态映射统一为「中文 + mono 原值 + title」；桌面增 `EngramViewModel` 基类，`Busy = true`
  站点由 11 处降为 0。
- **主题重算（真缺陷修复）**：桌面视图模型此前无 `ThemeService.Changed` 订阅，切到 Daylight 后
  语义色仍是暗色；现在按读取值取 token 并在切主题时重放数据，`HighlightTextBlock` 重建 Inlines。
- **护栏**：`test_web_views_contract`（18）、`test_web_sleep_contract`（10）、
  `test_web_faint_usage`（6）、`test_icons`（6）、`test_theme_parity` 的生成物同步断言，
  桌面 `ThemeBrushTests` 2 条 + `MotionTests` 的字号/颜色字面量上限守卫。
