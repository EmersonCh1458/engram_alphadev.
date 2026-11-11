# Engram beta 1 · 就绪清单

口径：只有**有证据**的项才算过。证据 = 可复现的命令 + 实测输出，或者仓库里的截图/报告。

> 计数口径（2026-10-25 复核）：Python **584**、p3b **77**、DSH hook **17/17**、桌面 headless **70/70**、
> `dotnet build` 0 warning。文中旧数（581 / 529 / 475 / 425 / 58 / 36）为历史，不再代表当前状态；
> 当轮基线见 [`docs/evidence/scenario-2026-10-25/REPORT.md`](evidence/scenario-2026-10-25/REPORT.md)，
> 上次全量审计见 [`docs/audit/2026-10-22-full-audit.md`](audit/2026-10-22-full-audit.md)。

## 核心（Python）

| 项 | 状态 | 证据 |
|---|---|---|
| 测试全绿 | ✅ | `python -m unittest discover -s tests` → 529 OK（2026-10-22 M2 后实测；基线 475，原 425 为历史） |
| p3b 流水线 | ✅ | `python -m unittest discover -s p3b -p "test_*.py"` → 76 OK |
| 人格作者通道（草案→启用→发布） | ✅ | 控制台与桌面两端 |
| 停用 / 恢复 | ✅ | `persona retire|restore`，两端按钮；`tests/test_persona.py` 三态用例 |
| 人格实时预览 | ✅ | `POST /api/persona/preview`（不写库、不消耗版本、同校验）；桌面/Web 都是 250ms 防抖 |
| 注入记账 | ✅ | `access_log(kind='recall')` 的 `source` 区分 cli/hook/console/mcp；**hook 改代码后必须重启 DSH**，`doctor` 的 `inject` 项只读核对 `source=hook` |
| 安装器 / 体检 | ✅ | `engram doctor --host dsh` 六项（含 `inject` 自动注入记账）；桌面接入页只读矩阵 |

## 桌面（app/）

| 项 | 状态 | 证据 |
|---|---|---|
| 7 个页面无占位 | ✅ | 总览/召回/记忆/睡眠/人格/接入/设置 |
| 构建 0 警告 | ✅ | `dotnet build app/Engram.App.csproj -c Debug` |
| headless 测试 | ✅ | 58/58（2026-10-22 M2 后实测；基线 46，原 36/36 为历史） |
| **双击启动** | ⚠️ | `Engram.exe`(apphost) 进不到托管 Main；**beta 走 `tools/run-app.cmd`**（已验证） |

## 数据 / Beta 内容

| 项 | 状态 | 说明 |
|---|---|---|
| 真实库里有人格 | ✅ | 1 个 active persona（dsh，v8，8 个版本）；草稿/启用在控制台与桌面都走过 |
| 人格发布到宿主原生面 | ⬜ | `~/.dsh/AGENTS.md` 只有 PROTOCOL 块，还没有 PERSONA 受管块：发布是独立一步，需要人再点一次 |
| 教训闭环（n_use） | ⬜ | `node` 表还没有 n_use 列，属 DB v5 设计题；`lesson_validation` 明确 skip |
| P5 灵枢迁移/对照 | ⬜ | 只读双跑对照未做；语料 251 文件 / 1.35 MB，源目录仍在被写 |

## 已知问题（beta 可带着发，但必须写在发布说明里）

1. **apphost 不启动** —— 用 `tools/run-app.cmd`；根因未查（`dotnet publish` 后同样）。
2. **`-EngramHome`/演示库** 只有在 `-UseDotnet` 下可用（同上一条的镜像）。
3. **`127.0.0.1:8765` 旧 serve** 可能占端口（本机实测残留一个旧版本进程，`/api/core` 返回 404）。
4. **retire 后恢复** 只回 draft，需要再启用一次（有意，不是缺陷）。
5. **接入页不做安装/卸载**（写宿主全局配置，留给终端命令）。
6. **节点 body 只能看不能编辑**（persona 除外）。
7. **改 hook JS / Python 核心后必须重启 DSH**：HMR 只重载配置，ESM 与 MCP 子进程仍是旧代码；`doctor` 的 `inject` 若持续 0 条 `source=hook`，先重启宿主再判断。
8. **真实库仍是 0 边**：`Trace Map` 的 1 跳邻居与 `explain` 的边列表目前只能展示证据来源；边生产者属后续工作。
9. **设置里的 capture/sleep 字段仍是「仅记录」**：`recall.budget/limit` 会在 `engram install --host dsh` 时快照进 hook；capture/sleep 的运行参数仍由 install/CLI 决定。

## Beta 建议顺序

1. 从 `tools/run-app.cmd` 启动，用现有 dsh persona 走一次「预览 → 发布」，把 PERSONA 受管块
   写进 `~/.dsh/AGENTS.md`；发布后 `persona verify` / `publish verify` 双绿。
2. 重启一次 DSH（让新 hook/MCP 进内存），确认 `doctor --host dsh` 的 `inject` 从 warn 变 ok。
3. P5 只读对照（`tools/`，禁止写 `~/.engram`），出一份召回质量报告；再用真实会话复核
   fuzzy 回退的命中率与噪声。
4. 查 apphost（`UseAppHost=false` 或自包含对照），修好后再改回双击。
