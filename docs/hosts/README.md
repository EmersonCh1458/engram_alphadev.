# 宿主接入

Engram 不是一个只在自己窗口里工作的应用：它要出现在你实际写代码的地方。
接入层把「宿主差异」收敛到一张注册表（`engram/hosts.py`），安装器
（`engram install`）负责写文件、记录哈希、校验、撤回。

## 原则

1. **能验证的才写。** 本机有 CLI / 有真实宿主能复验的，安装器直接写配置并跑
   `doctor`；没有运行时能验证的，只打印精确命令和片段（引导），不猜路径。
2. **不重排别人的文件。** JSON 配置只在结构里插入一个成员（逐字节保留其余内容），
   YAML 用受管块，Markdown 用 `BEGIN/END ENGRAM PROTOCOL` 标记。
3. **可逆。** 每次写都备份并记录 before/after 哈希；`uninstall` 先比对哈希，
   文件被手工改过就默认拒绝，避免吞掉你的编辑。
4. **不写人格。** 安装写的是「记忆协议」（何时 recall/remember/explain），
   人格仍然只由 `engram persona init` 显式创建。

## 矩阵（`engram hosts`）

| 宿主 | 指令文件 | MCP | 动态 hook | 状态 |
|---|---|---|---|---|
| dsh | `~/.dsh/AGENTS.md` | profile YAML 受管块 | ✅ 自动召回 + 捕获 | 已验证 |
| mimo | `~/.config/mimocode/AGENTS.md` | `mimocode.jsonc` 的 `mcp.engram` | ❌ | 已验证（`mimo mcp list`） |
| claude-code | `~/.claude/CLAUDE.md` | `~/.claude.json`（用 CLI 写） | ❌ | 配置级 |
| codex | `~/.codex/AGENTS.md` | `~/.codex/config.toml`（引导） | ❌ | 配置级 |
| cursor | `.cursor/rules/engram.mdc`（项目级） | `.cursor/mcp.json`（项目级） | ❌ | 配置级 |
| gemini-cli | `~/.gemini/GEMINI.md` | `~/.gemini/settings.json`（引导） | ❌ | 实验性 |
| hermes | — | — | ❌ | 不支持（用 `publish --target`） |

## 命令

```powershell
engram hosts                 # 检测本机宿主与成熟度
engram install --host dsh    # 引导式安装（会先打印计划，确认后写）
engram doctor --host dsh --deep
engram uninstall --host dsh
```

`--dry-run` 只打印计划；`--json` 输出机器可读步骤；`--no-md` / `--no-mcp` /
`--no-hook` 可以只装一部分。

## 共用的 MCP 启动命令

不依赖 `pip install`，也不依赖宿主的 `env`/`cwd` 支持：

```
<python> -c "import sys; sys.path.insert(0, r'<repo>'); from engram.cli import main; raise SystemExit(main(['--home', r'<home>', 'mcp']))"
```

`--home` 显式指向数据目录，`sys.path` 指向仓库；任何能启动子进程并说 stdio MCP 的
宿主都能用。
