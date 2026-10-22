# Claude Code（claude-code）

**本机状态：配置目录在（`~/.claude/settings.json`），但 `claude` CLI 不在 PATH。**
因此 MCP 只做引导：不盲改 `~/.claude.json`（那是 Claude 自己的大状态文件）。

## 检测

- `~/.claude/`、`~/.claude/settings.json`
- `claude` 在 PATH

## 写入什么

| 目标 | 内容 | 现在会不会写 |
|---|---|---|
| `~/.claude/CLAUDE.md` | 全局记忆文件里的 `ENGRAM PROTOCOL` 块 | ✅ 会（文件不存在则创建） |
| `~/.claude.json` 的 `mcpServers` | user 级 MCP 条目 | ❌ 不写（CLI 不在） |

## MCP：装好 CLI 之后

```powershell
claude mcp add --transport stdio engram -- <python> -c "import sys; sys.path.insert(0, r'C:\test\engram'); from engram.cli import main; raise SystemExit(main(['--home', r'C:\Users\<you>\.engram', 'mcp']))"
```

项目级也可以写 `.mcp.json`：

```json
{
  "mcpServers": {
    "engram": { "command": "<python>", "args": ["-c", "..."] }
  }
}
```

`~/.claude/CLAUDE.md` 同时被 MiMo Code 当作回退规则读取（`MIMOCODE_DISABLE_CLAUDE_CODE_PROMPT=1`
可关），所以这一份协议块对两个宿主都生效。

## 校验

```powershell
engram doctor --host claude-code --deep
claude mcp list
```

本机没装 CLI，`doctor` 会把 MCP 标成 config-only，不宣称运行验证。

## 撤回

```powershell
engram uninstall --host claude-code
```
