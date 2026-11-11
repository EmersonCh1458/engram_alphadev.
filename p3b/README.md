# Engram P3b：夜间反思流水线

独立于 LM Studio 的 llama.cpp worker。模型**零拷贝**读取配置的模型目录（模板示例在
`E:\models\...`，实际路径见下节「模板 + 设置覆盖」），进程用完即杀。

## 实测基线（本机，2026-10-19）

| 模型 | `-ngl` | tok/s | 显存 | 备注 |
|---|---|---|---|---|
| Qwen3.5-4B | 99 | **25.6** | 2915 MiB | 全量上卡 |
| Gemma-4-12B | 36 | **5.74** | 5945 MiB | 48 层中 36 层上卡，**最优点** |
| Gemma-4-12B | 40 | 4.18 | 5864 MiB | 溢出，**更慢** |

> `-ngl` 不是越大越快：超过甜点后 KV cache 与计算缓冲挤爆显存，速度反降。

## 为什么不用 Ollama

- Ollama 导入 GGUF 必复制进 `models/blobs`（[#1981](https://github.com/ollama/ollama/issues/1981) 维护者确认），零拷贝不可能。
- `OLLAMA_MODELS` 指向 junction 在 v0.40+ 会列不出模型（[#18949](https://github.com/ollama/ollama/pull/18949) 未合并）。
- 独立 `llama-server.exe -m <路径>` 直接 mmap，天然零拷贝。

## 为什么不用 LM Studio 内置引擎

LM Studio 2.13.0 的 llama.cpp 不认识 gemma4 的多模态投影：
```
clip_init: unknown projector type: gemma4uv
```
本项目要求**不省略多模态**，因此必须换新版独立构建。

## 安装

```powershell
# 已解压到 C:\llamacpp（构建 b11734 / 0.7.0-dev）
# llama-server.exe + cudart 已就位
```

## 怎么被调用

正常路径不需要手动跑 `worker.py`。`engram sleep run` 会把 emergence 阶段作为
一个 job 执行（默认读 `p3b/config.json`）：

```powershell
engram sleep run                      # 规则类整理 + 本地模型涌现
engram sleep run --no-emergence       # 只做规则类整理（无 GPU 时）
engram dream                          # 晨报：涌现以 [DRAFT] 出现在待裁决队列
```

- 模型文件/`llama-server` 缺失时，该 job 记为 `skipped` 并写明原因，不会拖垮整轮睡眠。
- `--dry-run` 与 `--no-emergence` 都不推理。
- worker 每写一条 insight 就落一行 `insight_written`，`sleep` 据此建 `emergence` 提案；
  中断后重跑，已写的不会重复建提案（按 fingerprint 去重）。

### 路径：模板 + 设置覆盖

`config.json` 是**模板**，不是运行时唯一来源。`engram models show` 会把模板和
`settings.json` 的 `models` 节合成后再展示（`source` 标出每一项来自哪里）：

```powershell
engram models scan --root D:\models             # 先看目录里有哪些 .gguf（相对路径）
engram models set --root D:\models --path summarizer=lmstudio-community/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q4_K_M.gguf
engram models migrate --to D:\models --move   # 先加 --dry-run 看计划
```

控制台和桌面应用会自动扫描 `models.root`，用下拉框选文件（写入相对路径），不需要
手敲；扫描同样只收 `.gguf`，并把 `mmproj` 单独标出来。

- 相对路径在 `models.root` 下解析，绝对路径原样使用；`mmproj: ""` 表示显式去掉投影
  （模板里挂了也不会继承），`path: null` 才表示回到模板。
- `sleep run` / `p3b_available()` / `flow validate` 都走这份合成结果，所以搬盘后不用手改
  `config.json`；`ENGRAM_P3B_CONFIG=<path>` 可指向另一份模板（测试、并行安装）。
- 迁移默认复制 + 校验大小 + 原子改名，最后才重指设置；`--move` 在设置写成功后删源。

## 提案与复核

涌现出来的东西**永远是 `draft` insight**，再包一层 `emergence` 提案进人工队列。
机械复核（`deterministic-rule-pass/v1`）只做机械判断，不判断意义：

| 规则 | 含义 |
|---|---|
| `emergence.insight` | 提案必须指向一个 insight 节点 |
| `emergence.evidence` | 该 insight 至少有一条证据 |
| `evidence.nonempty` | 证据 quote 不能是空白 |
| `emergence.support` | 至少 2 个不同来源支持 |
| `quote.literal` | 每条 quote 必须仍是其 episode 的字面子串 |
| `draft.not_fact` | 节点必须还是 `draft`，晋升要人工 |

裁决前会重跑一遍复核：证据在此期间被改动，审批直接失败而不是蒙混过关。

## 运行

```powershell
cd C:\test\engram\p3b
python worker.py                      # 新跑一轮
python worker.py --run <run_id> --resume   # 断点续跑
python worker.py --vram               # 只看显存
python -m unittest test_worker        # 16 条测试，不需要 GPU
```

## 结构

```
p3b/
├── worker.py        # 状态机 + CLI
├── server_mgr.py    # 启停 llama-server、-ngl 标定、OOM 判定
├── prompts.py       # 三阶段 System Prompt + JSON Schema
├── bridge.py        # 只读快照 + 走 CLI 写库
├── config.json      # 路径 / ngl / 预算
├── test_worker.py
└── runs/<run_id>.jsonl   # 每次转移先写这里，供续跑
```

## 流水线

```
SNAPSHOT → SUMMARIZE(4B) → [停 4B] → REFLECT(12B) → [停 12B] → GROUND(4B) → 写 insight → DONE
```

- **防幻觉**：`quote` 必须是模型实际看到的文本的逐字子串；`episode_id` 只能来自给定集合；
  写入走 `engram remember`，它还会再校验一次。
- **只写 draft**：insight 永远 `draft`，晋升属于有复核的睡眠 job。
- **内存最小化**：任何时刻只有一个 llama-server 进程；切换模型前 `taskkill` 并等到显存 < 300 MiB。

## 多模态

图片不是装饰，是会话内容。整条链路：

```
capture 保留 user 消息里的 image 块（≤4MB，超限写占位符而不是静默丢弃）
  → episode 里存 base64
  → worker 发现该会话有图，临时启动挂了 mmproj 的模型
  → 图片随 summarize 请求一起发出
```

- **能不开 vision 就不开**：Qwen3.5-4B **本身支持图像输入**，它的
  `mmproj-Qwen3.5-4B-BF16.gguf` 就放在同一目录。只要在 config 里挂上它，
  一个模型同时做文本和视觉，带图会话**完全不换模型**。
  > 曾经的错误：config 里 `"mmproj": ""` 让 4B 变成纯文本，于是我误以为
  > 「4B 没有图像能力」，改用 12B 做视觉——代价是 4.45 tok/s。
  > 修好后带图会话 21.57 tok/s，快约 4.8 倍。
- **视觉模型选择顺序**：`vision`（若配置）→ `summarizer` → `reflector`，
  取第一个挂了 mmproj 的。Gemma-4-E4B 可作备用，但当前不需要。
- **没有投影就拒绝**：若所有模型都没挂 mmproj，带图会话记为 `summary_skipped`，
  理由写明「不降级为纯文本」——绝不让模型在没看图的情况下复述文本。
- **怎么验证的**：`python vision_check.py` 拿一张纯红图直接问模型颜色。
  答案「红色」只存在于像素里、不在任何文本中，这就排除了「只是复述助手说过的话」。
- **图片怎么进入下游**：4B 看完图后**只输出文字摘要**（intent/actions/outcome），
  12B 拿到的是这些文字 + 节点列表，**不含图像**。所以 12B 不需要视觉。

## 已修复的坑

| 现象 | 原因 | 修法 |
|---|---|---|
| 4B 输出为空、`finish_reason=length` | Qwen3.5 默认开思考，schema 约束下一直写 thinking 直到耗尽 | 请求带 `chat_template_kwargs.enable_thinking=false` |
| 12B 在 LM Studio 加载失败 | 引擎版本太旧，不认识 `gemma4uv` | 换独立 llama.cpp b11734 |
| insight 写入失败 `--quote 需要同时给 --episode` | `--input -` 与 `--episode -` 争用 stdin | episode 改走临时文件 |
| `python -m engram` 在 p3b 下不可用 | 子进程 cwd 不在仓库根 | bridge 显式设置 `PYTHONPATH` |
| `tomllib` 导入失败 | 只有 3.11+ 有，本机 3.10 | config 改 JSON |
| **llama-server 静默 `exit code 1`，日志停在 `load_model`** | `stop()` 只等显存下降，没等进程真正退出；驱动先释放显存、进程还在收尾，新 server 在 CUDA 初始化时撞死 | `stop()` 改为等 `tasklist` 里没有 llama-server 再启动下一个，超时直接报错拒绝启动 |
| 定位上述问题时看不到真正的错误 | worker 的 stderr 混着 llama-server 启动日志，`[-400:]` 截在无关输出上 | `_worker_failure()` 优先提取 traceback 的异常行 |

## 配置要点

```json
"reflector": {"ngl": 36, "ctx": 4096, "mmproj": "...mmproj-gemma-4-12B-it-BF16.gguf"}
```
- 换模型或驱动后重跑 `server_mgr.calibrate()` 重新找甜点。
- `-np 1` 单并发，省显存。
- `CUDA_VISIBLE_DEVICES=0` 锁定单卡。
