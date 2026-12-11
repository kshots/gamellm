"""Run a program inside a headless gamescope session (a GPU-backed virtual screen).

Gamescope's headless backend renders with the real GPU but has no window or DRM
output. It exposes:
  * a nested Xwayland server (``:N``), where X11/Proton games run and where we
    inject input via XTEST (see :mod:`gamellm.core.input`);
  * a PipeWire video node carrying the composited output (see
    :mod:`gamellm.core.capture`).
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

_XWAYLAND_RE = re.compile(r"Starting Xwayland on (:\d+)")
_PW_NODE_RE = re.compile(r"stream available on node ID: (\d+)")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@dataclass
class HeadlessDisplay:
    """A gamescope headless session running ``command``.

    Use as a context manager, or call :meth:`start` / :meth:`stop`.
    """

    command: list[str]
    width: int = 1280
    height: int = 720
    fps: int = 30
    log_path: Path = Path("gamescope.log")
    extra_args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    # "vendor:device" hex ids, e.g. "8086:7d67" for the Intel iGPU. Gamescope
    # and the game are pinned to it. On this laptop gamescope headless segfaults
    # in the NVIDIA userspace driver at teardown, and running the AI client on
    # the iGPU also keeps the dGPU free for the user's game and the LLM.
    vk_device: str | None = "8086:7d67"

    x_display: str | None = None
    pipewire_node: int | None = None
    _proc: subprocess.Popen | None = None
    _log_file: object | None = None

    def start(self, timeout: float = 20.0) -> "HeadlessDisplay":
        args = [
            "gamescope",
            "--backend", "headless",
            "-w", str(self.width), "-h", str(self.height),
            "-W", str(self.width), "-H", str(self.height),
            "-r", str(self.fps),
            *(["--prefer-vk-device", self.vk_device] if self.vk_device else []),
            *self.extra_args,
            "--",
            *self.command,
        ]
        env = {**os.environ, **self.env}
        # Clients inside gamescope must not talk to the user's desktop compositor.
        env.pop("WAYLAND_DISPLAY", None)
        if self.vk_device:
            # Trailing "!" hides all other Vulkan devices from the client.
            env.setdefault("MESA_VK_DEVICE_SELECT", f"{self.vk_device}!")
            env.setdefault("__GLX_VENDOR_LIBRARY_NAME", "mesa")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_file = open(self.log_path, "w")
        self._proc = subprocess.Popen(
            args, stdout=self._log_file, stderr=subprocess.STDOUT, env=env,
            start_new_session=True,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"gamescope exited early (rc={self._proc.returncode}); see {self.log_path}")
            text = _ANSI_RE.sub("", self.log_path.read_text(errors="replace"))
            if self.x_display is None and (m := _XWAYLAND_RE.search(text)):
                self.x_display = m.group(1)
            if self.pipewire_node is None and (m := _PW_NODE_RE.search(text)):
                self.pipewire_node = int(m.group(1))
            if self.x_display and self.pipewire_node is not None:
                return self
            time.sleep(0.1)
        self.stop()
        raise TimeoutError(
            f"gamescope did not report display/pipewire node within {timeout}s "
            f"(display={self.x_display}, node={self.pipewire_node}); see {self.log_path}"
        )

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self, timeout: float = 10.0) -> None:
        if self._proc and self._proc.poll() is None:
            # Stop the app first and let gamescope exit on its own when its
            # primary child goes away; killing both at once is when crashes
            # were seen. Escalate to the whole process group only if needed.
            pgid = self._proc.pid
            for child in _children(self._proc.pid):
                _signal(child, 15)
            try:
                self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _signal(self._proc.pid, 15)
                try:
                    self._proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(pgid, 9)
                    except ProcessLookupError:
                        pass
                    self._proc.wait()
        if self._log_file:
            self._log_file.close()
            self._log_file = None

    def __enter__(self) -> "HeadlessDisplay":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


def _children(pid: int) -> list[int]:
    """Direct children of ``pid`` other than gamescope's own helpers."""
    out = []
    for task in Path(f"/proc/{pid}/task").glob("*"):
        try:
            kids = (task / "children").read_text().split()
        except OSError:
            continue
        for k in kids:
            try:
                comm = Path(f"/proc/{k}/comm").read_text().strip()
            except OSError:
                continue
            if comm.startswith("gamescope") or comm == "Xwayland":
                # The reaper wraps the real app; descend one level.
                if comm.startswith("gamescopereaper"):
                    out.extend(_children(int(k)))
                continue
            out.append(int(k))
    return out


def _signal(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass
