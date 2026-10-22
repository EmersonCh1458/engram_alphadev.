# Cursor（cursor）

Cursor 的规则和 MCP 都是**项目级**的，所以接入必须带 `--project`。

## 检测

- `~/.cursor/`（应用配置）
- `cursor` 在 PATH（本机没装 CLI，只有应用目录）

## 写入什么

| 目标 | 内容 |
|---|---|
| `<project>/.cursor/rules/engram.mdc` | frontmatter（`description` / `globs` / `alwaysApply`）+ 协议块 |
| `<project>/.cursor/mcp.json` | `mcpServers.engram`（JSON，只插入一个成员） |

frontmatter 必须在文件第一行，所以它放在受管块**外面**；协议块本身仍然由
`BEGIN/END ENGRAM PROTOCOL: cursor` 标记。卸载时如果文件是我们创建的，整个删除。

## 命令

```powershell
engram install --host cursor --project C:\path\to\repo
```

不带 `--project` 会直接拒绝（不会往 `~` 下猜路径）。

## 校验

```powershell
engram doctor --host cursor --project C:\path\to\repo
```

Cursor 本机没有 CLI，运行时验证要等它在编辑器里加载后目测 MCP 面板。
