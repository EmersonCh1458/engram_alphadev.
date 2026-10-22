# 参与开发

## 环境

- Python ≥ 3.10（核心零第三方依赖；开发期只用标准库 + `unittest`）
- Node ≥ 18（仅 DSH 适配器与可选的 zstd 预处理器）
- .NET 10 SDK + Windows（桌面端；Avalonia 12）

```powershell
git clone git@github.com:EmersonCh1458/engram.git
cd engram
python -m pip install -e .
```

## 测试

```powershell
python -m unittest discover -s tests -q          # 核心 / Web 契约
node --test adapters/dsh/test/hook.test.mjs       # DSH hook 适配器
dotnet build app/Engram.App.csproj -c Debug       # 桌面端
dotnet test app/Engram.App.Tests/Engram.App.Tests.csproj -c Debug
```

桌面端行为回归（需要 Windows 桌面会话）用 `tools/test-app.ps1`；它会启动无头 Core
与 Win32 窗口，跑导航/焦点/批量范围/动效等断言。

## 约定

- 只写本机：核心不依赖网络；`engram serve` 只绑 `127.0.0.1`。
- 前端零依赖、无构建步骤；`engram/web/` 里不使用 `innerHTML`（`ui.js` 有运行时拦截）。
- 记忆内容与截图属于用户数据：不要提交 `~/.engram`、`.engram/`、`docs/shots/` 或
  `p3b/runs/`；提交日志前先脱敏。
- 改动核心行为时同步更新 `DESIGN.md`、`docs/` 下的契约或 ADR，并在 PR 里附测试命令与结果。
