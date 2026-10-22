"""Find the best `-ngl` for the E4B tagger on this 6 GB card.

The 4B model went fully on-card (ngl=99) and the 12B peaked at 36/48 layers.
E4B sits between them, and its 946 MB projector competes for the same VRAM, so
the sweet spot has to be measured rather than guessed.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

from server_mgr import ModelSpec, ServerError, ServerManager, calibrate, vram_used_mib  # noqa: E402

CONFIG = Path(__file__).resolve().parent / "config.json"
MODEL = Path(r"C:\models\lmstudio-community\gemma-4-E4B-it-GGUF\gemma-4-E4B-it-Q4_K_M.gguf")
MMPROJ = Path(r"C:\models\lmstudio-community\gemma-4-E4B-it-GGUF\mmproj-gemma-4-E4B-it-BF16.gguf")


def main() -> int:
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    manager = ServerManager(
        exe=Path(config["server"]["exe"]),
        host=config["server"]["host"],
        port=int(config["server"]["port"]),
        log_path=Path(__file__).resolve().parent / "runs" / "e4b-calibrate.log",
        vram_limit_mib=int(config["vram"]["limit_mib"]),
        idle_mib=int(config["vram"]["idle_mib"]),
    )
    spec = ModelSpec(name="tagger", path=MODEL, mmproj=None, ngl=99, ctx=4096)
    print(f"idle vram: {vram_used_mib()} MiB")
    # Warm-up + measurement without the projector first: that isolates how many
    # layers fit before the mmproj has to be added on top.
    result = calibrate(
        manager, spec, candidates=[99, 40, 36, 32, 28, 24], probe_tokens=40
    )
    for trial in result["trials"]:
        if trial.get("ok"):
            print(f"  ngl={trial['ngl']:<4} {trial['tok_s']:>6} tok/s  {trial['vram_mib']} MiB")
        else:
            print(f"  ngl={trial['ngl']:<4} FAILED  {trial.get('error', '')[:80]}")
    print("best:", result["best"])
    manager.stop()
    print(f"idle after: {vram_used_mib()} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
