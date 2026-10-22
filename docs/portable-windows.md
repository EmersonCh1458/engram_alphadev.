# Windows 便携包

目标：解压后双击即可用，不要求系统预装 Python 或 .NET，桌面应用与浏览器控制台共用同一个
本地 Core 和同一份数据目录。

## 产物

`tools/package-win.ps1` 生成：

```
dist/
├── engram-<version>-win-x64.zip
└── SHA256SUMS.txt
```

zip 内部布局：

```
Engram.exe                      桌面壳（self-contained .NET 10）
Engram.dll / *.dll              .NET 运行时与 Avalonia 依赖
runtime/python/                 CPython 3.12 embeddable
runtime/python/python312._pth    导入路径：zip、.、..\site-packages
runtime/site-packages/engram/    核心（CLI / MCP / serve / web 静态资源）
engram-web.cmd                   只启动浏览器控制台
LICENSE / README.md
```

`Engram.exe` 启动时按固定优先级找解释器：

1. `ENGRAM_PYTHON`（开发用，显式覆盖）；
2. 包内 `runtime\python\python.exe`（存在即用，工作目录设为包根）；
3. PATH 上的 `python`（源码运行场景）。

因此便携包不会被机器上无关的 Python 干扰，也不会去猜仓库路径。

## 构建

```powershell
pwsh tools/package-win.ps1              # 默认跑三套测试，再 publish + 下载/校验 CPython + 打包
pwsh tools/package-win.ps1 -SkipTests   # CI 已单独跑过测试时
pwsh tools/package-win.ps1 -OutDir D:\dist -Version 0.1.2
```

要点：

- CPython embeddable 版本与 SHA-256 固定在校验参数里（默认 3.12.10），下载被镜像或篡改会直接失败。
- `DebugType=None` + 删除 `*.pdb`，zip 约 60 MB；未启用 `PublishTrimmed`（Avalonia 反射较多，裁剪有风险）。
- 打包脚本不修改仓库，只在 `%TEMP%` 组装后压缩；`-OutDir` 默认是仓库下 `dist/`（已 gitignore）。

## 冒烟

```powershell
pwsh tools/smoke-package.ps1 -ZipPath dist/engram-0.2.0-win-x64.zip
```

脚本会：解压到 `%TEMP%` 的新目录 → 用临时 `ENGRAM_HOME` 初始化 → 启动 `Engram.exe` →
等待 `%TEMP%\engram-app.log` 里的 handshake → 请求 `/api/overview` 与首页 →
确认首页带 token meta → 结束进程树并清理。全程不读真实 `~/.engram`。

> 不要把解压目录放在带 **Low 完整性级别**的目录里（例如某些受管沙箱工作区）。
> 本仓库开发时就遇到：同一份 `Engram.exe` 在普通目录可正常启动，在低完整性目录里
> 会在托管 `Main` 之前卡住，且不写日志。便携包应放在普通用户目录。

## 运行行为

- 桌面应用启动 `serve --port 0 --no-open --print-endpoint`，读取 handshake 后连接；
  关闭窗口时随进程树结束 Core。
- 菜单「更多 → 在浏览器打开 Web 控制台」用当前 Core 的 loopback 地址打开浏览器；
  首页由服务端注入一次性 token，写操作仍受服务端校验。
- `engram-web.cmd` 先幂等 `init`，再 `serve --port 0`（自动打开浏览器）；没有桌面壳也能用。
- 只监听 `127.0.0.1`，不开放局域网；数据默认 `%USERPROFILE%\.engram`。

## 已知限制

- 未做代码签名：首次运行可能触发 SmartScreen；企业环境需自行签名。
- 未做自动更新；升级 = 下载新 zip 覆盖（数据目录独立，不受影响）。
- 仅 `win-x64`；未提供 arm64、安装器或单文件发布。
- 便携包内是源码形态的 `engram` 包（非 wheel），升级核心即替换该目录。
