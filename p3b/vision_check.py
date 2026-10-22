"""Prove the vision path end-to-end: does the model actually read the pixels?

The pipeline's own summary is not proof - it can copy what the assistant
already said in the transcript. This script asks the model a question whose
answer exists ONLY in the image, and compares against the known pixel colour.
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

from server_mgr import ModelSpec, ServerManager, vram_used_mib  # noqa: E402
from worker import load_config, spec_from  # noqa: E402

CONFIG = Path(__file__).resolve().parent / "config.json"


def ask(manager, spec, image_b64, question):
    manager.start(spec)
    try:
        return manager.chat(
            [{"role": "user", "content": question}],
            max_tokens=60,
            images=[image_b64],
        )
    finally:
        manager.stop()


def main() -> int:
    config = load_config(CONFIG)
    # Prefer the small dedicated vision model; fall back like the pipeline does.
    order = [name for name in ("vision", "summarizer", "reflector") if name in config["models"]]
    name = next(
        (
            item for item in order
            if config["models"][item].get("mmproj")
        ),
        None,
    )
    if name is None:
        print("没有挂载 mmproj 的模型")
        return 1
    spec = spec_from(config, name)
    manager = ServerManager(
        exe=Path(config["server"]["exe"]),
        host=config["server"]["host"],
        port=int(config["server"]["port"]),
        log_path=Path(__file__).resolve().parent / "runs" / "vision-check.log",
        vram_limit_mib=int(config["vram"]["limit_mib"]),
        idle_mib=int(config["vram"]["idle_mib"]),
    )
    image = base64.b64encode(
        (Path(__file__).resolve().parent / "shot.png").read_bytes()
    ).decode()
    question = "这张图片主要是什么颜色？只回答颜色名，不要解释。"
    print(f"model      : {spec.name}  ngl={spec.ngl}")
    print(f"expected   : 红色（纯红像素）")
    result = ask(manager, spec, image, question)
    answer = result["choices"][0]["message"]["content"].strip()
    elapsed = result["_elapsed_s"]
    print(f"question   : {question}")
    print(f"answer     : {answer}")
    print(f"elapsed    : {elapsed}s   tok_s={result['_tok_s']}")
    print(f"vram_idle  : {vram_used_mib()} MiB")
    return 0 if "红" in answer else 1


if __name__ == "__main__":
    raise SystemExit(main())
