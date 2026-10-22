# Codex（codex）

**本机状态：`~/.codex/config.toml` 在，但 `codex` CLI 不在 PATH。**
v1 只写指令文件；TOML 用引导（Python 3.10 没有 `tomllib`，不冒险写）。

## 检测

- `~/.codex/`
- `~/.codex/config.toml`
- `codex` 在 PATH

## 写入什么

| 目标 | 内容 | 现在会不会写 |
|---|---|---|
| `~/.codex/AGENTS.md` | 全局指令文件的 `ENGRAM PROTOCOL` 块 | ✅ 会 |
| `~/.codex/config.toml` | `[mcp_servers.engram]` | ❌ 只打印片段 |

## MCP 片段

```toml
[mcp_servers.engram]
command = 'C:\...\python.exe'
args = ['-c', 'import sys; sys.path.insert(0, ''C:\\test\\engram''); ...']
```

（TOML 单引号字符串里的单引号要写成两个，反斜杠保持字面量。）
手工加完用 `codex --version` 或让它启动一次确认能连上。

## 校验

```powershell
engram doctor --host codex
```

本机没有 CLI，因此 MCP 只会显示「引导」，不会宣称已验证。

## 撤回

```powershell
engram uninstall --host codex
```
