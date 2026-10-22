"""Start/stop the standalone llama-server and probe the GPU.

One server process at a time: the 6 GB card cannot hold both models, so the
pipeline stops one before starting the other and waits for VRAM to drop.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ServerError(RuntimeError):
    pass


def _nvidia_used_mib() -> int | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            timeout=15,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        return int(out.decode().split()[0])
    except (ValueError, IndexError):
        return None


def vram_used_mib() -> int:
    value = _nvidia_used_mib()
    if value is None:
        raise ServerError("nvidia-smi 不可用，无法确认 GPU 状态")
    return value


def kill_servers() -> None:
    subprocess.run(
        ["taskkill", "/F", "/IM", "llama-server.exe"], capture_output=True, check=False
    )


def _server_pids() -> list[int]:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/FO", "CSV", "/NH"],
            timeout=20,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    pids: list[int] = []
    for row in out.decode("utf-8", errors="replace").splitlines():
        parts = [cell.strip('"') for cell in row.split('","')]
        if len(parts) >= 2 and parts[0].lower().startswith("llama-server"):
            try:
                pids.append(int(parts[1]))
            except ValueError:
                continue
    return pids


def wait_servers_gone(*, timeout: float = 30.0) -> bool:
    """Block until no llama-server process is left.

    VRAM dropping is NOT proof the process has exited: the driver frees the
    context before the process is reaped, and a half-dead server still holds
    its CUDA state. Starting a new server in that window is what produced the
    silent `exit code 1` during CUDA init. So wait on the process, not on the
    memory counter.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _server_pids():
            return True
        kill_servers()
        time.sleep(0.5)
    return not _server_pids()


def wait_vram_below(target_mib: int, *, timeout: float = 60.0) -> int:
    """Wait until the card is idle again; returns the final reading."""
    deadline = time.monotonic() + timeout
    reading = vram_used_mib()
    while reading > target_mib and time.monotonic() < deadline:
        time.sleep(1.5)
        reading = vram_used_mib()
    return reading


@dataclass
class ModelSpec:
    name: str
    path: Path
    mmproj: Path | None
    ngl: int
    ctx: int


class ServerManager:
    def __init__(
        self,
        *,
        exe: Path,
        host: str,
        port: int,
        log_path: Path,
        vram_limit_mib: int = 6000,
        idle_mib: int = 300,
    ) -> None:
        self.exe = exe
        self.host = host
        self.port = port
        self.log_path = log_path
        self.vram_limit_mib = vram_limit_mib
        self.idle_mib = idle_mib
        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self.current: ModelSpec | None = None

    # -- lifecycle ------------------------------------------------------
    def stop(self) -> None:
        """Stop every server and wait for the processes to actually be gone.

        Waiting only for VRAM to fall is not enough: the driver releases the
        context before the process is reaped, and starting the next server in
        that window aborts CUDA init with a silent `exit code 1`.
        """
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        kill_servers()
        gone = wait_servers_gone()
        if self._proc is not None:
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None
        self._proc = None
        self.current = None
        if not gone:
            raise ServerError("旧的 llama-server 进程没有退出，拒绝启动新的（会导致 CUDA 初始化崩溃）")
        wait_vram_below(self.idle_mib)

    def start(self, spec: ModelSpec, *, timeout: float = 300.0) -> None:
        if not Path(spec.path).exists():
            raise ServerError(f"模型文件不存在: {spec.path}")
        if spec.mmproj is not None and not Path(spec.mmproj).exists():
            raise ServerError(f"多模态投影文件不存在: {spec.mmproj}（不允许省略多模态）")
        self.stop()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = open(self.log_path, "w", encoding="utf-8", errors="replace")
        args = [
            str(self.exe),
            "-m", str(spec.path),
            "-ngl", str(spec.ngl),
            "-c", str(spec.ctx),
            "-fa", "on",
            "-np", "1",
            "--host", self.host,
            "--port", str(self.port),
        ]
        if spec.mmproj is not None:
            args += ["--mmproj", str(spec.mmproj)]
        env = os.environ.copy()
        env.setdefault("CUDA_VISIBLE_DEVICES", "0")
        self._proc = subprocess.Popen(
            args,
            stdout=self._log_handle,
            stderr=self._log_handle,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.current = spec
        self._wait_ready(timeout)

    def _log_text(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def _wait_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            text = self._log_text()
            if "unknown projector type" in text or "failed to load multimodal" in text:
                raise ServerError(
                    "多模态投影加载失败（mmproj 与 llama.cpp 版本不兼容）；"
                    "按设计这里不会降级为纯文本，请升级 llama.cpp 构建"
                )
            if "out of memory" in text.lower():
                raise ServerError(_oom_detail(text))
            if "listening on" in text:
                used = vram_used_mib()
                if used > self.vram_limit_mib + 200:
                    raise ServerError(
                        f"显存占用 {used} MiB 超过上限 {self.vram_limit_mib} MiB："
                        f"ngl={self.current.ngl} 过高，需要降低"
                    )
                return
            if self._proc is not None and self._proc.poll() is not None:
                raise ServerError(f"llama-server 提前退出：\n{text[-800:]}")
            time.sleep(1.5)
        raise ServerError(f"llama-server 在 {timeout:.0f}s 内没有就绪")

    # -- inference ------------------------------------------------------
    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 256,
        temperature: float = 0.2,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 900.0,
        disable_thinking: bool = True,
        images: list[str] | None = None,
    ) -> dict[str, Any]:
        if images:
            # Attach to the last user turn, which is what a vision chat
            # template expects. Refusing here is deliberate: sending an image
            # to a server without a projector would either error or, worse, be
            # silently ignored while the model talks as if it had seen it.
            if self.current is None or self.current.mmproj is None:
                raise ServerError(
                    "这次调用带了图像，但当前 llama-server 没有加载多模态投影；"
                    "按设计不降级为纯文本"
                )
            messages = _with_images(messages, images)
        payload: dict[str, Any] = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if disable_thinking:
            # Qwen3.5 emits reasoning tokens by default. Under a JSON-schema
            # constraint it keeps writing them until max_tokens and returns an
            # empty content string, so every structured call disables thinking.
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "engram", "schema": json_schema},
            }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"http://{self.host}:{self.port}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise ServerError(f"推理失败 HTTP {exc.code}: {detail}") from exc
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller
            raise ServerError(f"推理失败: {exc}") from exc
        elapsed = time.perf_counter() - started
        usage = data.get("usage") or {}
        completion = int(usage.get("completion_tokens") or 0)
        data["_elapsed_s"] = round(elapsed, 2)
        data["_tok_s"] = round(completion / elapsed, 2) if elapsed > 0 else 0.0
        return data


def _with_images(
    messages: list[dict[str, Any]], images: list[str]
) -> list[dict[str, Any]]:
    """Return a copy of `messages` whose last user turn carries the images."""
    out = [dict(message) for message in messages]
    target = None
    for index in range(len(out) - 1, -1, -1):
        if out[index].get("role") == "user":
            target = index
            break
    if target is None:
        raise ServerError("要附加图像，但消息里没有 user 轮次")
    text = out[target].get("content")
    if not isinstance(text, str):
        text = ""
    blocks: list[dict[str, Any]] = [{"type": "text", "text": text or "（见附图）"}]
    for data in images:
        blocks.append(
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}
        )
    out[target]["content"] = blocks
    return out


def _oom_detail(text: str) -> str:
    match = re.search(r"(out of memory[^\n]*)", text, re.IGNORECASE)
    return f"显存不足：{match.group(1) if match else 'out of memory'}"


def calibrate(
    manager: ServerManager,
    spec: ModelSpec,
    *,
    candidates: list[int],
    probe_tokens: int = 32,
) -> dict[str, Any]:
    """Try a descending list of `-ngl` values and keep the fastest.

    Measured on this card: speed is NOT monotonic in `-ngl` - past the sweet
    spot the KV cache and compute buffers spill and throughput falls. So the
    sweep keeps the best measured value instead of the largest one that loads.
    """
    trials: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None
    for ngl in candidates:
        probe = ModelSpec(spec.name, spec.path, spec.mmproj, ngl, spec.ctx)
        try:
            manager.start(probe, timeout=300)
            manager.chat([{"role": "user", "content": "ping"}], max_tokens=probe_tokens)
            result = manager.chat(
                [{"role": "user", "content": "用一句话说明什么是记忆巩固。"}],
                max_tokens=probe_tokens,
            )
            record = {
                "ngl": ngl,
                "tok_s": result["_tok_s"],
                "vram_mib": vram_used_mib(),
                "ok": True,
            }
            if best is None or record["tok_s"] > best["tok_s"]:
                best = record
        except ServerError as exc:
            record = {"ngl": ngl, "ok": False, "error": str(exc)[:200]}
        trials.append(record)
        if not record["ok"]:
            # an OOM here means larger values will fail too
            break
    return {"best": best, "trials": trials}
