# DeepSeek Harness（dsh）

Engram 的一等宿主：协议块 + MCP 工具 + 动态召回/捕获。

## 检测

- `~/.dsh/`（`DSH_HOME`）
- `~/.dsh/profiles/web/cordis.patch.yml`
- `dsh` 在 PATH

## 写入什么

| 目标 | 内容 |
|---|---|
| `~/.dsh/AGENTS.md` | `<!-- BEGIN/END ENGRAM PROTOCOL: dsh -->` 受管块 |
| `~/.dsh/profiles/web/cordis.patch.yml` | `# >>> engram managed >>>` 块：`mcp-engram`（MCP）+ `engram-hook`（钩子） |
| `~/.dsh/profiles/web/engram-hook` | 指向本仓库 `adapters/dsh/` 的 junction（不复制） |

`mcp-engram` 行：

```yaml
- id: mcp-engram
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: engram
    transport: stdio
    command: '<python>'
    args: ['-c', '<bootstrap>']
    failOnStartupError: false
```

`engram-hook` 行指向 `./engram-hook/index.js`（profile 基准目录）。两条行由
`install.dsh_profile_rows()` 生成，安装器和文档共用同一份定义。

## hook 做什么

- `system-prompt/assemble`：取最后一条**真人**用户消息（`source.kind === "user"`，
  跳过 relay），先去掉行首 `/command` 并截断，再异步跑 `engram --json recall`；命中就把
  `{name:"engram:recall", text:"【Engram 记忆】…", interpolate:false}` 推进
  `assembly.contexts`；同一轮只跑一次，1.5s 超时，失败只 warn（每会话一次，带 stderr 尾部）。
- `session/event` 的 `turn/end`：spawn `engram capture --session <id> --host dsh`
  （幂等）；子代理会话跳过。
- **子代理判据**是 `header.origin === "subagent" || header.delegationDepth > 0`。
  `parentSession` 只表示 fork 血缘（seeded 主会话也有），不能用来判断子代理。
- 总开关 `ENGRAM_DISABLED=1`；`capture.enabled` 可在行配置里关。

## HMR 与重启

DSH 的 HMR 会重新读取配置与 plugin 行，所以 `install/uninstall` 写/删受管块通常
**不需要重启**。但有两件事 HMR 做不到，必须重启 DSH：

1. 改 hook 的 JS 文件：ESM 模块已被加载进程缓存，不会热替换；
2. 改 Python 核心后：MCP 子进程是安装/加载时 spawn 的，仍跑旧代码。

判断线上到底有没有生效，看 `engram doctor --host dsh` 的 `inject` 项：它只读
`access_log` 里 `source=hook` 的召回行。装了新 hook 但一直 0 条，最可能就是宿主进程
还在跑旧模块。

## 校验

```powershell
dsh --profile web --dump-config | Select-String "id: mcp-engram|id: engram-hook"
engram doctor --host dsh --deep
```

`doctor --deep` 会真的启动 MCP 服务并握手，断言 5 个工具（recall / remember /
explain / persona / status）。常规 doctor 还会检查 `inject`：`access_log(kind='recall')`
里有没有 `source=hook` 的自动注入行（只读 `mode=ro`，不碰库）。安装器在写 live profile
**之前**先把受管块当作 `--patch` overlay 跑一次 `dsh --dump-config`，组合失败就不写；
写后复验失败会自动还原备份。

## 撤回

```powershell
engram uninstall --host dsh
```

移除 AGENTS.md 的协议块、profile 的受管块、junction；`cordis.patch.yml` 逐字节
恢复到安装前。HMR 会重新组合，hook 随之卸载。

## 手工兜底

如果不想让安装器改 profile：把上面的两行手工加到 profile 的 patch 里，并自己建
`~/.dsh/profiles/web/engram-hook` 的 junction（`cmd /c mklink /J`）。
