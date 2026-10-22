# MiMo Code（mimo）

本机已验证：`mimo mcp list` 能显示 `engram connected`。

## 检测

- `~/.config/mimocode/`（`mimocode.jsonc`）
- `mimo` 在 PATH

## 写入什么

| 目标 | 内容 |
|---|---|
| `~/.config/mimocode/AGENTS.md` | 新建（或追加）`ENGRAM PROTOCOL` 块；这是 mimo 的全局规则文件 |
| `~/.config/mimocode/mimocode.jsonc` | `mcp.engram = {type:"local", command:[...], enabled:true}` |

JSONC 里只**插入一个成员**：其余字节（缩进、内联对象、注释位置）保持不动。
写入前后都会 `json.loads` 校验结构，结构不一致就放弃写入。如果文件里本来就有
注释，`mimo mcp add` 是更稳妥的替代路径（它是交互式的，安装器不替你点）。

## 命令形状

```json
{
  "mcp": {
    "engram": {
      "type": "local",
      "command": ["<python>", "-c", "import sys; sys.path.insert(0, 'C:\\\\test\\\\engram'); ..."],
      "enabled": true
    }
  }
}
```

## 校验

```powershell
mimo mcp list          # 应出现 engram connected
engram doctor --host mimo --deep
```

## 撤回

```powershell
engram uninstall --host mimo
```

从备份逐字节恢复 `mimocode.jsonc`；`AGENTS.md` 是我们创建的则删除，否则只移除
协议块。
