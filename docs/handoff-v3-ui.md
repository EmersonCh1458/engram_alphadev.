# Engram V3.0「有人味」UI 重构 — 移交说明

> 写于 2026-11-11。交接对象：接手的 OpenCode 会话。
> 这份文档只讲**当前这轮前端/UI-UX 重构**。产品、后端、睡眠流水线、宿主接入的历史
> 全部在 `HANDOFF.md`（很长，按日期追加）与 `ROADMAP.md` 里，不要重复读。

---

## 0. 一句话状态

分支 `refactor/v2.4-ui` 上，V3.0 计划 **P0–P3 已完成并提交、四项验证全绿**；
**P4–P7 未开始**。设计契约是 `DESIGN.md`，本轮已按计划逐条修订并写明理由。

```
P0 设计系统 ✅ b6c5e19   P1 shell/chrome ✅ d634d0f
P2 总览+记忆 ✅ 479fe33 / ed87ead / 616cfaa / 8fab204
P3 睡眠+召回 ✅ b241920（桌面）/ 02ed4d8（web）
P4 人格/宿主/模型/设置 ⬜   P5 动效接线 ⬜   P6 文案 🟡   P7 回归+文档 ⬜
```

分支上共 14 个提交，其中 6 个是 V3 之前的纯重构（`bd95332` 是基线）：

```
bd95332 chore: 重构基线 — 收拢未提交的 V2.3 工作与本地垃圾
ad739fe refactor(design): 单一 token 源与 Lucide 图标两端生成
1407b7d refactor(web): 控制台对齐 DESIGN §6 契约并抽出公共件
bdeedfc refactor(app): 统一 Busy 脚手架、修复主题重算、收敛视图散落样式
dd8c00e docs: 记录 V2.4 前端重构、token 单源 ADR 与新增契约
4fd3af8 refactor(app): 拆分三个超大视图模型（纯移动，行为不变）
b6c5e19 feat(design): V3.0 设计系统 — 表面阶梯、字阶补档、动效三类预算
d634d0f feat(shell): V3.0 P1 — Lucide 导航图标、命令面板皮肤、命令栏瘦身
479fe33 feat(web): V3.0 P2 — 总览排版与词汇的第一批修正
ed87ead feat(app): V3.0 P2 — 总览固定列网格、日期列 84px、资料库分组标签
616cfaa fix(app): 总览与睡眠的标题、状态说同一种语言
8fab204 feat(ui): V3.0 P2 — 记忆页两端收口：日期不裁、状态中文、分栏有天有地
b241920 feat(app): V3.0 P3 — 睡眠工作台材质分层、操作条左说明右按钮、裁决签名时刻
02ed4d8 feat(web): V3.0 P3 — 睡眠/召回两端落地：报告带收紧、操作条左说明右按钮、召回单行结果与右栏正文
```

---

## 1. 环境与常用命令（Windows）

```powershell
# 仓库
cd C:\test\engram
git checkout refactor/v2.4-ui

# Python 全量测试（约 65–70 秒）
python -m unittest discover -s tests

# 生成物是否漂移（必须 in sync，否则先 --write）
python tools/gen_tokens.py --check
python tools/gen_icons.py --check
python tools/gen_tokens.py --write      # 改 design/tokens.dtcg.json 之后
python tools/gen_icons.py --write       # 增删 design/icons/lucide/*.svg 之后

# 桌面构建 + headless 测试（约 10 秒 + 6 秒构建）
dotnet build app/Engram.App.csproj -c Debug
pwsh -NoProfile -File tools/test-app.ps1

# 控制台演示实例（不要指向真实 ~/.engram）
python -m engram --home .engram/ui-demo serve --port 8791 --no-open
# → http://127.0.0.1:8791

# 截图：web 用 CDP 驱动（chrome --screenshot 会抓空白帧，别用）
node tools/shoot-web.mjs http://127.0.0.1:8791/ docs/shots/v3/x.png 1360 860
# 桌面截图
pwsh -NoProfile -File tools/shoot-app.ps1
```

环境：Python 3.10+、.NET 10（Avalonia 12）、Chrome（`C:\Program Files\Google\Chrome\Application\chrome.exe`）。
**不新增第三方依赖**：web 是原生 ESM + CSS + CSP 零构建，桌面是 Avalonia + 手写样式。

### 演示数据（不在 git 里）

`.engram/` 整个目录被 `.gitignore` 忽略（里面是本地库、截图、探针），所以**换机器后
`ui-demo` 不存在**，上面那些命令会建出一个空库。重建一份够用的演示数据：

```powershell
python -m engram --home .engram/ui-demo init
# 抓一条真实会话（本机 ~/.dsh 下最新的会话日志），再用规则类 job 生成待裁决提案
python -m engram --home .engram/ui-demo capture --latest
python -m engram --home .engram/ui-demo sleep run --no-emergence --budget 40
python -m engram --home .engram/ui-demo status
```

`--no-emergence` 是必须的：不加会去加载本地模型（7 GB），在没装模型的机器上会跳过但很慢。
`docs/shots/` 同理不入库（截图可能含真实记忆标题），要看现状就自己跑一次截图命令。
真机上的 `ui-demo` 当前有 6 节点 / 6 证据 / 3 条待裁决 / 1 次睡眠运行，够撑满两端的列表页。

---

## 2. 当前验证基线（交接时的真实数字）

| 命令 | 结果 |
| --- | --- |
| `python -m unittest discover -s tests` | **694 tests OK** |
| `pwsh -NoProfile -File tools/test-app.ps1` | **126 total, 0 errors, 0 failed** |
| `dotnet build app/Engram.App.csproj -c Debug` | **0 警告 0 错误** |
| `python tools/gen_tokens.py --check` | tokens in sync |
| `python tools/gen_icons.py --check` | icons in sync |

**任何一批改动完成后必须回到这四条**，并贴出真实输出。数字只允许因新增测试而上升，
测试数、断言数、阈值、白名单**只允许按契约修订流程改**（见 §5）。

---

## 3. 已完成部分（P0–P3）：做了什么 + 为什么

### P0 设计系统（`b6c5e19`）

针对原始审查的 7 条「罪状」，先改地基：

- **表面阶梯**（暗色）：`Panel #141a1e` / `Panel2 #1b2228` / `Panel3 #222b31` / `Hover #1e252b` /
  `Selected #26303a` / `SelectedStrong #2c3740` / `Line #2c353b`。原来 `bg #0a0c0f` 与
  `panel #101416` 的比值只有 1.02，肉眼不可辨，整页像一块黑板；现在相邻 1.09–1.31:1，
  层次靠**色阶**不靠阴影（Material 3 tonal surfaces 的做法）。
- **TextFaint 提亮** `#8a8479 → #918b80`：新 Panel2 上原来只有 4.33:1，低于 4.5 契约。
- **字阶补档**：新增 `--fs-title: 20px / --lh-title: 26px`（面板级衬线标题），
  `--fs-section 14.5 → 14`。原来 28px 衬线页题下面直接掉到 13px，中间是断崖。
  **11px micro 方案被否决**：与 §3「信息文本下限 12px」和 `tests/test_visual_floor.py` 冲突。
- **动效预算 120–200ms → 80–240ms 三档**：反馈 80 / 入场 140 / 签名 220–240。
  新增 token `--dur-press 80 / --dur-enter 140 / --dur-stagger 24 / --dur-signature 220 /
  --dur-theme 200 / --dur-count 200`（count 在 P3 补）与签名曲线
  `cubic-bezier(0.34, 1.3, 0.64, 1)`（**只允许 trace 画入与裁决飞离两处**）。
- 桌面侧 `app/Services/MotionPlan.cs` 同步：新增 `Press/Enter/Stagger/Signature/ThemeCross`
  计算属性 + `SignatureEasing`（自写 `CubicBezierEasing`，**不用弹簧**——两端必须跑同一条
  函数，弹簧会让计时改动后桌面与 web 漂移）。
- 决策记录：`docs/adr/0004-v3-design-system.md`。

### P1 shell 与 chrome（`d634d0f`）

- 导航 8 项接入 Lucide 图标（`design/icons/lucide/` 20 个图标 → web sprite + Avalonia
  `StreamGeometry` 双端生成）。16px 用 `stroke-width 1.5`（24 网格的 2 在 16px 上偏重）。
- 选中态统一为「2px 铜左边 + SelectedStrong 底」，web 用 `inset 2px 0 0`（用边框会挤动 1px）。
- 命令面板重做：Panel2 底、`--radius-lg`、选中行左侧铜刻度、底部一行快捷键提示。
- **删掉命令栏常驻后退/前进**（`DESIGN.md:86` 契约修订已入库）：两个按钮大部分时间禁用，
  却占着视线第一落点；`Alt+←/→` 历史键位保留，`HeadlessShellTests` 全部照旧通过。

### P2 总览与记忆（`479fe33` `ed87ead` `616cfaa` `8fab204`）

- **总览列表列参差的真根因**：行模板是 Fluent `Button`，默认 `HorizontalAlignment=Left`
  会缩到内容宽度，导致 Grid 的 `*` 列退化成 Auto。修法是给行 `HorizontalAlignment="Stretch"`，
  再把列定成 `84,10,56,*,76,84`。
- **日期列 64 → 84 + `NoWrap`**：`MM-dd HH:mm` 在 64px 里必然裁掉分钟（旧截图是「10-31 20」）。
- **状态与类型说中文**：`app/Models/Display.cs` 的 `StatusLabel()` 与 web `js/ui.js` 的
  `STATUS_LABEL` 同词表；原始枚举进 `ToolTip`。
- **标题单行化**：`Display.OneLine()`（折叠换行/连续空格，只改显示层）。
- **资料库补「按类型 / 按状态」两个组标题**（截图回归发现的唯一硬缺陷：`4/4/2/1` 与 `9/2`
  共享一个标题无法分辨）。
- **记忆页分栏「有天有地」**：web 新增 `.split--spine`（列表 `1fr` / 明细 `minmax(340px,380px)`）、
  无选中时右栏是**实体空态板**（虚线边 + Panel2 底）；桌面补 `.title` 面板级标题、
  `MaxLines="2"`、日期 84、状态中文。
- **chip 降级**：类型胶囊从「一排铜药丸」改中性胶囊 + 5px 类型色点
  （`TYPE_TONE`：experience→ok、lesson/skill/insight→info、claim→warn、其余 muted）。

### P3 睡眠与召回（`b241920` `02ed4d8`）

桌面：
- 队列行 `Panel2` / 详情面 `Panel`（原来两栏同材质像一块布）；挂在 `ListBoxItem` 上而不是行
  模板 Border 上，否则会被选中态覆盖。
- 操作条改「左说明 / 右按钮」：根因不是 `TextAlignment`，而是 `TextWrapping="Wrap"` +
  `MaxWidth="680"` 在 `*` 列里自我居中。
- 详情头部「类型色条 + 类型名 / 状态点 + 中文状态」，与记忆页逐字同形；筛选 `DRAFT` 改
  「仅草稿 + DRAFT 尾注」。
- **签名时刻**：裁决后行左移 8px 淡出 180ms + 头部待裁决计数滚动 200ms，用签名曲线；
  reduced 下直接置位。飞离与重读**并行**（串行会先等 180ms 再等网络，那一下读成卡顿）。
- 测试技巧：`DispatcherTimer` 在 xUnit v3 headless runner 里不 tick，动画实现必须用
  `Stopwatch + await Task.Delay(16ms)` 才能被测试观察到。

web：
- 运行记录表「只有 445px」的真根因：`renderRuns` 在**没有选中时仍然建了 `.split`**，
  `.detail-pane:empty` 只隐藏元素，`minmax(340px,40%) 1fr` 轨道仍在 → 左栏只拿 40%。
- 「提案」页顶部换成 56px 紧凑报告带（完整三列带留在晨报页）：三列带约 380px 高，
  在 1360×860 下会把唯一操作条挤出首屏。先试过 `sticky bottom`，截图证明它会压住最后几行队列。
- 召回页结果行改 38px 单行（类型/标题/命中方式/分数），正文、来源、分数条搬进右栏；
  正文要再取 `/api/node/{id}`（`/api/recall` 的 cards 没有 body/host/updated_at）；
  注入预览与分项解释表格移到下方全宽 section——那是宿主真正收到的文本。
- 召回首屏是实体空态面板：标题 + 一句解释 + 三条可点示例查询。
- 提案标题是裸节点 id 时显示「未命名提案」：规则收敛到 `js/ui.js` 的 `subjectTitle()`，
  与桌面 `Display.ProposalTitle` 同一条规则（`/^[a-z0-9_]{12,}$/` 且含 `_`）。

---

## 4. 剩余工作（P4–P7）

### P4 人格 / 宿主 / 模型 / 设置（未开始）

现状问题（截图回归已确认）：

| 页面 | 现状 | 要改成 |
| --- | --- | --- |
| 人格（两端） | 空态是画布正中两行散文；「发布」标签挤在分栏线 | 空态 = 图标 + 两行文案 + 一条命令的构图，四周对称留白；标签与分栏线之间留 `space-3` |
| 接入/宿主（两端） | 宿主矩阵列宽随内容；`未安装/已安装` 混用 | 列固定；状态走 §7 双标（中文 + mono 原始值） |
| 模型 | 表单分区无字阶 | 分区用 `.h2`(14) / `.label`(12)，字段间距 4 的倍数 |
| 设置 | **内容被 sticky 保存条压住，没有底部 padding** | 内容区补 `padding-bottom: 保存条高度 + space-4`；保存条只在有未保存改动时出现 |

文件域：`app/Views/{PersonaView,HostsView,ModelsView,SettingsView}.axaml` +
对应 ViewModel；`engram/web/views/{persona,hosts,models,settings}.js` + `app.css`。

### P5 动效接线（token 已就位，未接线）

- trace map 环 `stroke-dashoffset` 画入 220ms + 节点 30ms 错峰。
- 页面/分区入场上移 4px + 淡入 140ms，分区错峰 24ms，**最多 3 拍**（不要每行都弹）。
- 按压反馈 `scale(0.98)` 80ms（web `.btn:active`，桌面 `PointerPressed`）。
- 主题切换只做表面色 200ms 交叉淡化（`--dur-theme`）。
- **红线**：axaml 里禁止出现 `Duration="..."` 字面量（`MotionTests` 会拦），时长必须走
  `MotionPlan`；不要引入呼吸/粒子/glow/grain/滚动驱动/物理弹簧。

### P6 文案（做了一半）

已顺手修：状态中文、类型中文、裸 id 标题、`仅草稿 DRAFT`、空态措辞。
还欠：错误 banner 说清「失败对象 + 下一步」；按钮文案精确化（`通过（a）` 这类保留，
但 `提交`→`保存改动`、`确定`→动词化）；桌面剩余裸枚举（`ModelsView`、`HostsView`）。

### P7 回归与文档（未开始）

- `DESIGN.md` 加 **§15 V3.0 变更记录**（§12–14 是 V2.2/2.3/2.4 的格式样板）。
- `ROADMAP.md` 加 V3.0 段落与阶段表更新；`CHANGELOG.md` 的 `[Unreleased]` 补 P0–P7 条目。
- 跑一次完整截图回归：`tools/shoot-app.ps1`（1360×860 / 1096×720 / 960×560 / 125% DPI）
  + `tools/shoot-web.mjs` 八页两端，逐张看过再收尾。
- `docs/adr/0004-v3-design-system.md` 已有，收尾时把 P4–P7 的决策补进去或另开 0005。

---

## 5. 契约与纪律（违反会被测试拦下，别绕过）

1. **`DESIGN.md` 是契约，不是文档。** 改行为先改它。任何与它冲突的实现都算 bug。
2. **测试不许静默放宽。** 这些测试钉的是字面量/阈值，改它们必须在提交信息里点名理由：
   - `tests/test_theme_parity.py`：`DARK_EXPECTED`/`LIGHT_EXPECTED` 逐字节钉死 33 色，
     `LEGACY` 禁用一批旧蓝灰十六进制。
   - `tests/test_theme_contrast.py`：只对浅色做数学验证（≥4.5 / ≥7 / ≥3），暗色只钉
     `text/bg` 与 `dim/bg`。
   - `tests/test_web_contract.py`：`/api/...` 端点双向对齐；`:288` 的 list-feedback
     选择器（`.nav a` / `.row-item` / `.recall-card` / `tbody tr.clickable`）**类名不能删，
     只能改语义**。
   - `tests/test_web_views_contract.py`：睡眠页一串字面量（`仅 DRAFT`、`确认前零写`、
     `class: "sleep-bar"`、`data-mode: "empty"`、`executePending` 的串行循环形状）。
   - `tests/test_web_faint_usage.py`：`--faint` 不许画功能文字（白名单很短）。
   - `tests/test_web_motion.py`：每个动效 token 的精确 ms + reduced 全 0 + DESIGN §8 必须出现
     对应字符串。
   - `app/Engram.App.Tests/MotionTests.cs`：axaml 禁 `Duration="`、禁 `#RRGGBB` 字面量、
     每文件内联 `FontSize` **棘轮预算只减不增**（`SleepView 43`、`ModelsView 32` 等）。
3. **token 与图标单一源。** 只改 `design/tokens.dtcg.json` / `design/icons/lucide/*.svg`，
   然后 `--write`；手改 `tokens.css` / `Tokens.axaml` / 画布 `<style>` / `DESIGN.md §2`
   会被 `--check` 打回（marker 区块外面可以动，里面不行）。
4. **reduced-motion 必须归零。** 所有动画分支都要有 reduced 路径：直接置终值，不位移。
5. **12px 信息文本下限。** 不许 10.5/11px（`test_visual_floor.py`）。
6. **零网络、零依赖。** 控制台不引 CDN/构建链；桌面不加包。
7. **提交粒度 = 一个阶段一个提交**，提交信息写：根因 → 改法 → 变异验证 → 验收输出。
   不要 `git add -A` 混进无关文件；不要提交 `docs/shots/`（已被 `.gitignore` 忽略，
   因为截图可能含真实记忆标题）。

---

## 6. 已知遗留问题（诚实清单，未修）

桌面睡眠页（P3 收尾时的遗留，按严重度排）：

1. 机械复核列表被操作条切掉半行，无滚动条、无底部渐隐，静态图读起来像渲染 bug。
2. 同一个数字说两遍：`待裁决 [1 条]` 胶囊 + 右侧 `1 / 1 条`。
3. 队列栏只有一个行时，下面约 300px 纯 Bg 黑，整栏像洞（栏本身没有底色）。
4. `筛选行：全部类型 | 仅草稿 DRAFT | 全选 清空` 读成三个互不相关的词；
   `全选/清空` 是无边框 ghost，在 Bg 上没有可点感。
5. `复制 id` 孤零零挂在头部最右，与它要复制的 id 那行没有视觉关联。
6. 详情里 `[DRAFT]` 全宽重边框压在 meta 行正下方，比内容还重。
7. 昨夜卡右侧「0 edges written · 裁决只记录决定，不写语义边」离「还没解决」列很远，
   卡片右端一大片空。
8. 180ms 飞离 / 200ms 滚动在静态截图里看不见，只有测试能证明（这不是缺陷，别去「修」）。
9. 类型色条 2×12 圆角在头部仍像一根竖线（`|`）——再改要同时动记忆页的共享刻度几何。

---

## 7. 踩坑清单（省你几小时）

- **Avalonia 12**：`ILayoutRoot` / `LayoutManager` 是 internal，headless 测试里用
  `window.UpdateLayout()` 连调两次（第一次建行容器，第二次在已知尺寸里 arrange）。
- **`Easing` 子类**：重写的是 `public override double Ease(double progress)`，
  不是 `EaseCore`；`SpringEasing` 没有带参构造。
- **`DispatcherTimer` 在 headless runner 里不 tick**：动画要用 `Stopwatch + Task.Delay`。
- **XML 注释里不许出现 `--`**（Avalonia 的 `AVLN1001` + `XmlTextReaderImpl.ParseComment`），
  生成器注释里写 `--write` 会直接编译失败（已改成「that tool's write flag」）。
- **`chrome --headless=new --screenshot` 会抓空白帧**（时序），用 `tools/shoot-web.mjs`
  （CDP，等 `#view` 有子节点再抓）；`--dump-dom` 常拿到空骨架，别据此判断渲染 bug。
- **不要用「亮像素行程」扫截图测列宽**：抗锯齿像素会骗你，输出几万行垃圾。裁剪 2x 放大用眼睛核，
  或用 headless 断言量 Bounds。
- **ColumnDefinitions 的 `*` 会被内容撑成 Auto**：容器（尤其 Fluent `Button`）必须
  `HorizontalAlignment="Stretch"`，否则列参差。
- **CSS 容器查询 vs 视口查询**：侧栏里的三列布局要问「这一列多宽」（`@container`），
  问视口（`@media`）会在侧栏里把句子压成两三个字。
- **`position: sticky` 放底部会压住最后几行**，先量高度再决定。
- **`createElement("svg")` 出来的是 HTML 元素，不渲染**；用 `createElementNS`。
- **`/api/proposals` 的已裁决项不会离开列表**（状态 accepted → applied/rejected），
  所以「计数滚动」必须滚 pending 子集，不是 `rows.length`。
- **子代理容易只侦查不动手**：派活时写死「先动手、再解释」，并给互斥文件域。

---

## 8. 建议的工作方式

1. **mockup 先行**：每个页面组先出 1360×860 的 HTML 样板（真实 demo 数据），
   截图给用户看，点头后再落代码。样板放在 `docs/redesign/`，用
   `chrome --headless=new --window-size=1360,860 --screenshot` 渲染。
2. **两端并行、文件域互斥**：桌面只碰 `app/**`，web 只碰 `engram/web/**`，
   测试文件也分开；否则同文件冲突。
3. **先量再改**：改之前用截图或 headless 断言拿到「现在的实际数字」（列宽、行高、对比度），
   改完用同一把尺子复量。区分「我以为的缺陷」和「像素证明的缺陷」——本轮至少有 4 次
   是放大后才证伪的误判。
4. **变异验证**：新增的守卫断言要故意改坏一次，确认它真的会红，再改回来。

---

## 9. 关键文件地图

```
DESIGN.md                          设计契约（§2 token 表 / §3 字阶 / §6 页面 / §8 动效 / §10 a11y / §11 验证）
PRODUCT.md                         产品原则（证据优先 / 显式保存 / 不放假数据）
design/tokens.dtcg.json            token 单一源（颜色 + 几何 + 动效，含每端白名单与顺序）
design/icons/lucide/*.svg          图标源（ISC，20 个）
tools/gen_tokens.py                生成 css / axaml / canvas / DESIGN §2（--write / --check）
tools/gen_icons.py                 生成 web sprite / Avalonia StreamGeometry
tools/shoot-web.mjs                CDP 截图（web）
tools/shoot-app.ps1                桌面截图
engram/web/css/{tokens,motion,app}.css   tokens 生成物 / 动效 token / 全部样式
engram/web/js/{ui,api,app}.js       UI 原语（pill/statusBadge/emptyState/subjectTitle）/ API / 路由与主题
engram/web/views/*.js              八个页面视图
app/Styles/{Tokens,Icons}.axaml    桌面 token（生成物）+ 图标（生成物）+ 手写样式
app/Services/MotionPlan.cs         桌面动效单一源
app/Models/Display.cs              桌面文案与枚举映射（StatusLabel / TypeLabel / ProposalTitle / OneLine）
app/Views/*.axaml                  桌面八个页面 + MainWindow
app/Engram.App.Tests/*.cs          headless 布局/动效/契约测试（126 条）
tests/test_web_*.py                web 契约与动效测试
tests/test_theme_*.py              三端 token 一致性 + 对比度数学验证
docs/adr/0003-token-single-source.md   token 单源决策
docs/adr/0004-v3-design-system.md      V3 设计系统决策（本轮）
docs/redesign/{a-editorial,b-paper,c-console}.{html,png}  三方向样板（方向最终定为「一套系统两副皮肤」）
```

---

## 10. 接手第一件事

```powershell
cd C:\test\engram
git checkout refactor/v2.4-ui
git log --oneline -3
python -m unittest discover -s tests          # 应为 694 OK
pwsh -NoProfile -File tools/test-app.ps1      # 应为 126 / 0 failed
python tools/gen_tokens.py --check; python tools/gen_icons.py --check
```

四条全绿 → 从 **P4** 开始，按 §4 的表逐页改，每页一组：改契约（DESIGN）→ 改代码 →
截图 → 加守卫断言 → 变异验证 → 提交。

如果四条里有红的，先修红的，不要在上面叠新功能。

### 给 OpenCode 的第一句话（可直接复制）

```text
读 AGENTS.md 与 docs/handoff-v3-ui.md，然后 checkout refactor/v2.4-ui。
先跑 §1 的四条验证确认基线（应为 694 / 126 / 0 警告 / 生成物 in sync）。
从 §4 的 P4 开始：人格、宿主、模型、设置四页按表逐项改，每页一组
「改 DESIGN 契约 → 改代码 → 截图 → 加守卫断言 → 变异验证 → 提交」。
不要读 HANDOFF.md 的历史日志（858 行，与当前 UI 工作无关）。
不要把测试阈值、白名单、断言放宽来让红灯变绿；先判断是实现错了还是测试写错了。
```
