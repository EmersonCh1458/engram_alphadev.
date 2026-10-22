# Gemini CLI（gemini-cli）

**本机未安装**（没有 `~/.gemini`，也没有 `gemini`）。接入标为 `experimental`：
只给引导，写入需要显式 `--accept-experimental`。

## 约定

- 全局上下文：`~/.gemini/GEMINI.md`
- 设置：`~/.gemini/settings.json`（`mcpServers`）

## 引导

`~/.gemini/settings.json`：

```json
{
  "mcpServers": {
    "engram": {
      "command": "<python>",
      "args": ["-c", "import sys; sys.path.insert(0, r'<repo>'); ..."]
    }
  }
}
```

指令文件里放同一份 `ENGRAM PROTOCOL` 块即可（`engram install --host gemini-cli
--accept-experimental` 会写）。

## 校验

```powershell
gemini --version
engram doctor --host gemini-cli
```

未安装时 `doctor` 会明确报 `host: fail`，不要把它当成接入成功。
