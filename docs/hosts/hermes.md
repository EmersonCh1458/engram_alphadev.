# Hermes（hermes）

本机没有 Hermes，也没有稳定的全局 markdown 规则文件可写。**本轮不支持自动接入。**

Hermes 的人格通道是 `SOUL.md`（计划阶段调研过），但它不是「指令文件」，写错会
影响身份而不是规则。要发布人格，用显式的 `--target`：

```powershell
engram publish --host hermes --target C:\path\to\SOUL.md
```

`publish` 只在目标文件存在时写受管块，绝不替你创建身份文件。

## 为什么不做

- 没有本机运行时可以验证；
- 路径与格式没有官方文档支持；
- 猜一个路径然后写进去，正是 Engram 明确拒绝的事（见 `docs/hosts/README.md` 原则 1）。

等有 Hermes 环境并确认 `SOUL.md` 的语义后，再往 `engram/hosts.py` 加一条注册表
记录即可，安装器与文档会自动跟上。
