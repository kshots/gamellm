"""Grab frames from a PipeWire video node (e.g. gamescope's output stream).

Uses a ``gst-launch-1.0`` subprocess that writes raw RGBx frames to stdout, so
the venv needs no GStreamer bindings. A background thread keeps only the most
recent frame: the agent always looks at "now", never at a backlog.
"""

from __future__ import annotations

import io
import subprocess
import threading
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image


@dataclass
class Frame:
    rgb: np.ndarray  # (H, W, 3) uint8
    t: float  # time.monotonic() when received
    index: int

    def to_image(self) -> Image.Image:
        return Image.fromarray(self.rgb)

    def to_png(self, max_side: int | None = None) -> bytes:
        img = self.to_image()
        if max_side and max(img.size) > max_side:
            img.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def to_jpeg(self, max_side: int | None = None, quality: int = 85) -> bytes:
        img = self.to_image()
        if max_side and max(img.size) > max_side:
            img.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()


class FrameGrabber:
    """Continuously pull frames from PipeWire ``node`` at up to ``fps``."""

    def __init__(self, node: int, width: int, height: int, fps: int = 5):
        self.node, self.width, self.height, self.fps = node, width, height, fps
        self._frame_bytes = width * height * 4
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._latest: Frame | None = None
        self._count = 0
        self._stop = threading.Event()

    def start(self) -> "FrameGrabber":
        pipeline = (
            f"pipewiresrc target-object={self.node} always-copy=true do-timestamp=true "
            f"! videoconvert ! videoscale ! videorate drop-only=true "
            f"! video/x-raw,format=RGBx,width={self.width},height={self.height},framerate={self.fps}/1 "
            f"! fdsink fd=1 sync=false"
        )
        self._proc = subprocess.Popen(
            ["gst-launch-1.0", "-q", *pipeline.split()],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
        )
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        return self

    def _reader(self) -> None:
        assert self._proc and self._proc.stdout
        out = self._proc.stdout
        while not self._stop.is_set():
            buf = bytearray()
            while len(buf) < self._frame_bytes:
                chunk = out.read(self._frame_bytes - len(buf))
                if not chunk:
                    return
                buf += chunk
            arr = np.frombuffer(bytes(buf), dtype=np.uint8).reshape(self.height, self.width, 4)[:, :, :3]
            with self._cond:
                self._count += 1
                self._latest = Frame(rgb=arr.copy(), t=time.monotonic(), index=self._count)
                self._cond.notify_all()

    def latest(self) -> Frame | None:
        with self._lock:
            return self._latest

    def wait_frame(self, after_index: int = 0, timeout: float = 5.0) -> Frame:
        """Block until a frame newer than ``after_index`` arrives."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._latest is None or self._latest.index <= after_index:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    err = ""
                    if self._proc and self._proc.poll() is not None and self._proc.stderr:
                        err = self._proc.stderr.read().decode(errors="replace")[-500:]
                    raise TimeoutError(f"no new frame within {timeout}s {err}".strip())
                self._cond.wait(remaining)
            return self._latest

    @property
    def frames_received(self) -> int:
        return self._count

    def stop(self) -> None:
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def __enter__(self) -> "FrameGrabber":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
