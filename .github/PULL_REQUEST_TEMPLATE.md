## 做了什么

<!-- 一句话说明这个 PR 的改动。 -->

## 为什么

<!-- 关联 issue；没有 issue 时说明动机。 -->

## 验证

- [ ] `python -m unittest discover -s tests -q`
- [ ] `node --test adapters/dsh/test/hook.test.mjs`
- [ ] `dotnet test app/Engram.App.Tests/Engram.App.Tests.csproj -c Debug`
- [ ] 涉及便携包时：`pwsh tools/package-win.ps1 -SkipTests` + `tools/smoke-package.ps1`

## 边界

- [ ] 没有提交真实 `~/.engram` 数据、截图或凭据
- [ ] 涉及写操作时说明了失败/回滚路径
