# AGENTS.md — 在本仓库工作前先读这个

Engram = 本地持久记忆（Python 标准库 + SQLite/FTS5）+ DSH hook/MCP + 本机 Web 控制台
（原生 ESM/CSS，零构建）+ Avalonia 桌面端。

**当前正在进行：V3.0「有人味」前端重构，分支 `refactor/v2.4-ui`，P0–P3 已完成，P4–P7 未开始。**
交接说明（含每一步的根因、剩余任务、踩坑清单、文件地图）：
**[`docs/handoff-v3-ui.md`](docs/handoff-v3-ui.md)** ← 接手必读。

---

## 硬规则

1. **`DESIGN.md` 是契约。** 行为和视觉上的任何更改先改它，再改代码；提交信息里写明哪一节、
   为什么改。`PRODUCT.md` 是产品原则（证据优先 / 显式保存 / 不放假数据）。
2. **四条验证必须全绿，且要贴真实输出：**
   ```powershell
   python -m unittest discover -s tests          # 694 条
   pwsh -NoProfile -File tools/test-app.ps1      # 126 条 headless
   dotnet build app/Engram.App.csproj -c Debug   # 0 警告 0 错误
   python tools/gen_tokens.py --check; python tools/gen_icons.py --check
   ```
3. **不许静默放宽测试。** 钉字面量/阈值的测试（`test_theme_parity`、`test_theme_contrast`、
   `test_web_contract`、`test_web_views_contract`、`test_web_faint_usage`、`test_web_motion`、
   `app/Engram.App.Tests/MotionTests.cs`）只能**按契约修订流程**改，并在提交信息里逐条点名理由。
   遇到「实现变了所以断言红了」时，先判断是测试写错了还是实现错了——大多数情况是实现错了。
4. **单一源。** 颜色/几何/动效只改 `design/tokens.dtcg.json`，图标只改
   `design/icons/lucide/*.svg`，然后 `--write`。手改 `tokens.css` / `Tokens.axaml` /
   画布 `<style>` / `DESIGN.md §2` 的生成区块会被 `--check` 打回。
5. **零依赖、零网络、零构建。** web 不引 CDN 或打包器；桌面不加 NuGet 包；
   `serve` 只绑 `127.0.0.1`，写接口要 token。`tests/test_model.py` 会扫网络 import。
6. **12px 信息文本下限**，reduced-motion 下所有位移/时长归零（直接置终值）。
7. **别碰真实库。** 手动验证用 `--home .engram/ui-demo`；`docs/shots/` 被 gitignore
   （截图可能含真实记忆标题），不要强行提交。

## 提交

一个阶段一个提交。提交信息写四段：**根因 → 改法 → 变异验证 → 验收输出**。
例：`feat(web): V3.0 P3 — …`。不要 `git add -A` 混进无关文件。

## 分工建议

桌面只碰 `app/**`，web 只碰 `engram/web/**`，测试各自新增文件；并行时文件域互斥。

## 常用命令

```powershell
python -m engram --home .engram/ui-demo serve --port 8791 --no-open
node tools/shoot-web.mjs http://127.0.0.1:8791/ docs/shots/v3/x.png 1360 860
pwsh -NoProfile -File tools/shoot-app.ps1
```

不要用 `chrome --headless=new --screenshot` 抓 web（会得到空白帧，时序问题）。
