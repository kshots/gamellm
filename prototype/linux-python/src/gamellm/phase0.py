"""Phase 0 plumbing checks.

  smoke      launch an X11 app in headless gamescope, capture it, inject input,
             and confirm the screen changed (optionally ask the VLM to read it)
  capture    measure sustained capture rate from a running app (default: vkcube)
  bench-vlm  time the VLM on a screenshot: load, prefill (image), decode
  run        launch an arbitrary command (e.g. the game) headless and save
             periodic screenshots, for manual inspection

Example:
  uv run python -m gamellm.phase0 smoke --vlm qwen3.6:35b-a3b
  uv run python -m gamellm.phase0 bench-vlm --image shot.png --model qwen3.6:35b-a3b
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from gamellm.core.capture import FrameGrabber
from gamellm.core.display import HeadlessDisplay
from gamellm.core.input import XInput
from gamellm.core.llm import VLM

OUT = Path("runs")


def gpu_mem_mib() -> int:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    ).stdout.strip().splitlines()
    return int(out[0]) if out else -1


def frame_diff(a: np.ndarray, b: np.ndarray) -> float:
    """Fraction of pixels that changed noticeably."""
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return float((d > 24).mean())


def cmd_smoke(args: argparse.Namespace) -> int:
    run = OUT / f"smoke-{time.strftime('%Y%m%d-%H%M%S')}"
    run.mkdir(parents=True)
    marker = "GAMELLM_INPUT_OK"
    disp = HeadlessDisplay(
        command=["konsole", "--separate", "--hide-menubar", "--hide-tabbar"],
        width=args.width, height=args.height, log_path=run / "gamescope.log",
        env={"QT_QPA_PLATFORM": "xcb"},
    )
    with disp:
        print(f"[ok] gamescope headless up: X={disp.x_display} pipewire node={disp.pipewire_node}")
        with FrameGrabber(disp.pipewire_node, args.width, args.height, fps=10) as grab:
            time.sleep(args.settle)
            before = grab.wait_frame(timeout=10)
            before.to_image().save(run / "before.png")
            print(f"[ok] captured frame #{before.index} {before.rgb.shape[1]}x{before.rgb.shape[0]}")

            inp = XInput(disp.x_display)
            inp.click("left", args.width // 2, args.height // 2)  # focus
            inp.type_text(f"echo {marker}\n")
            time.sleep(1.0)
            after = grab.wait_frame(after_index=before.index, timeout=10)
            after.to_image().save(run / "after.png")
            changed = frame_diff(before.rgb, after.rgb)
            print(f"[{'ok' if changed > 0.001 else 'FAIL'}] screen changed after typing: "
                  f"{changed:.2%} of pixels")

            if args.vlm:
                vlm = VLM(args.vlm)
                r = vlm.ask(
                    "This is a screenshot of a terminal. Quote exactly any line of output "
                    "that contains the word GAMELLM. Reply with only the text.",
                    images=[after.to_png()],
                )
                seen = marker in r.content
                print(f"[{'ok' if seen else 'FAIL'}] VLM read back: {r.content.strip()[:120]!r}")
                print(f"      {r.summary()}")
            inp.close()
    print(f"artifacts: {run.resolve()}")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    cmd = args.command or ["vkcube", "--wsi", "xcb"]
    with HeadlessDisplay(command=cmd, width=args.width, height=args.height,
                         log_path=OUT / "capture-gamescope.log") as disp:
        with FrameGrabber(disp.pipewire_node, args.width, args.height, fps=args.fps) as grab:
            first = grab.wait_frame(timeout=15)
            t0, n0 = time.monotonic(), first.index
            time.sleep(args.seconds)
            last = grab.latest()
            rate = (last.index - n0) / (time.monotonic() - t0)
            print(f"requested {args.fps} fps, got {rate:.1f} fps at {args.width}x{args.height}; "
                  f"GPU mem in use {gpu_mem_mib()} MiB")
    return 0


def cmd_bench_vlm(args: argparse.Namespace) -> int:
    from PIL import Image
    import io

    img = Image.open(args.image).convert("RGB")
    if max(img.size) > args.max_side:
        img.thumbnail((args.max_side, args.max_side))
    def encode(nonce: int) -> bytes:
        # Perturb a corner each run so Ollama can't reuse the cached image prefill.
        im = img.copy()
        im.putpixel((0, 0), (nonce * 37 % 256, nonce * 91 % 256, nonce * 13 % 256))
        im.paste((nonce * 53 % 256,) * 3, (0, 0, 16, 16))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        return buf.getvalue()

    opts = {"num_gpu": args.num_gpu} if args.num_gpu is not None else {}
    vlm = VLM(args.model, think=args.think, num_ctx=args.ctx, options=opts)
    mem0 = gpu_mem_mib()
    prompt = args.prompt or (
        "You are controlling a player character in a video game. Describe what is on screen "
        "in 3 short bullet points, then say what single action you would take next."
    )
    results = []
    for i in range(args.runs):
        r = vlm.ask(prompt, images=[encode(i + int(time.time()))])
        results.append(r)
        print(f"run {i + 1}: {r.summary()}")
        if i == 0:
            print("--- response (run 1) ---\n" + r.content.strip()[:800] + "\n---")
    warm = results[1:] or results
    print(json.dumps({
        "model": args.model,
        "image_size": img.size,
        "gpu_mem_before_mib": mem0,
        "gpu_mem_after_mib": gpu_mem_mib(),
        "ollama_ps": [{"name": m["name"], "size_vram_gib": round(m.get("size_vram", 0) / 2**30, 1),
                       "size_total_gib": round(m.get("size", 0) / 2**30, 1)} for m in vlm.loaded()],
        "warm_mean_wall_s": round(sum(r.wall_s for r in warm) / len(warm), 2),
        "warm_mean_prefill_s": round(sum(r.prefill_s for r in warm) / len(warm), 2),
        "warm_mean_decode_tok_s": round(
            sum(r.output_tokens / r.decode_s for r in warm if r.decode_s) / len(warm), 1),
    }, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    run = OUT / f"run-{time.strftime('%Y%m%d-%H%M%S')}"
    run.mkdir(parents=True)
    with HeadlessDisplay(command=args.command, width=args.width, height=args.height,
                         log_path=run / "gamescope.log", env=dict(e.split("=", 1) for e in args.env),
                         ) as disp:
        print(f"X={disp.x_display} node={disp.pipewire_node}; screenshots every {args.every}s -> {run}")
        with FrameGrabber(disp.pipewire_node, args.width, args.height, fps=2) as grab:
            t_end = time.monotonic() + args.seconds
            n = 0
            while time.monotonic() < t_end and disp.running:
                time.sleep(args.every)
                f = grab.latest()
                if f:
                    n += 1
                    f.to_image().save(run / f"shot_{n:03d}.png")
                    print(f"shot {n}: frame #{f.index}, GPU mem {gpu_mem_mib()} MiB", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gamellm.phase0", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def size(sp):
        sp.add_argument("--width", type=int, default=1280)
        sp.add_argument("--height", type=int, default=720)

    s = sub.add_parser("smoke"); size(s)
    s.add_argument("--vlm", help="Ollama model to read the screen back (optional)")
    s.add_argument("--settle", type=float, default=3.0)
    s.set_defaults(fn=cmd_smoke)

    c = sub.add_parser("capture"); size(c)
    c.add_argument("--fps", type=int, default=10)
    c.add_argument("--seconds", type=float, default=10)
    c.add_argument("command", nargs="*")
    c.set_defaults(fn=cmd_capture)

    b = sub.add_parser("bench-vlm")
    b.add_argument("--image", required=True)
    b.add_argument("--model", default="qwen3.6:35b-a3b")
    b.add_argument("--runs", type=int, default=4)
    b.add_argument("--max-side", type=int, default=1280)
    b.add_argument("--ctx", type=int, default=16384)
    b.add_argument("--think", action="store_true")
    b.add_argument("--num-gpu", type=int, help="layers to offload to GPU (rest on CPU) to cap VRAM")
    b.add_argument("--prompt")
    b.set_defaults(fn=cmd_bench_vlm)

    r = sub.add_parser("run"); size(r)
    r.add_argument("--seconds", type=float, default=120)
    r.add_argument("--every", type=float, default=10)
    r.add_argument("--env", action="append", default=[], help="KEY=VALUE for the launched program")
    r.add_argument("command", nargs="+")
    r.set_defaults(fn=cmd_run)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
