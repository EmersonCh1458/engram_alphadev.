# 安全策略

Engram 是本地优先的记忆工具：数据保存在本机 `~/.engram`，`engram serve` 只绑定
`127.0.0.1`，并校验 `Host` / `Origin`；写操作需要页面内注入的一次性 `X-Engram-Token`。

## 报告漏洞

请优先通过 GitHub 的私密漏洞报告（Security → Report a vulnerability）联系维护者。
不要在公开 issue 中贴出密钥、真实记忆内容或个人路径。

本仓库抓取的界面截图可能含真实记忆数据，**不随仓库发布**；提交截图或日志证据前请先脱敏
（`~/.engram`、主机名、用户名、会话内容）。

## 范围

- `engram/`：核心库、CLI、MCP server、`engram serve`（Python 标准库，零第三方依赖）。
- `engram/web/`：本机控制台（原生 ESM/CSS，无构建、无 CDN）。
- `app/`：Windows 桌面端（Avalonia/.NET 10）。
- `adapters/dsh/`：DSH hook 适配器（Node ESM）。
