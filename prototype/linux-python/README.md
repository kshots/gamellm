# gamellm

A local, LLM-driven second player that runs its own game client on a headless virtual screen.
It sees frames, presses keys and moves the mouse like a person, and works with the live player.
Satisfactory is the first target. The full feasibility plan and the reasons for a hybrid design
(structured game state plus scripted skills, instead of pixels alone) are in the plan notes. This
file records what has been built and measured.

## Layout (paths relative to this folder)
- `src/gamellm/core/display.py`: runs a command inside `gamescope --backend headless`. It finds the nested Xwayland display and the PipeWire video node.
- `src/gamellm/core/capture.py`: reads frames from that PipeWire node through a `gst-launch-1.0` subprocess and keeps only the latest frame.
- `src/gamellm/core/input.py`: injects keyboard and mouse into the nested X display through XTEST (python-xlib). The user's desktop is not affected.
- `src/gamellm/core/llm.py`: Ollama `/api/chat` client with images, tools and timing stats.
- `src/gamellm/phase0.py`: plumbing checks (`smoke`, `capture`, `bench-vlm`, `run`).

## Phase 0 findings (2026-12-11, RTX PRO 5000 Laptop 24 GB + Intel ARL iGPU)
| Check | Result |
|---|---|
| Headless gamescope renders a Vulkan app (vkcube, X11 WSI) | Works. |
| PipeWire capture at 1280×720 | Steady 10 fps when requested. |
| XTEST input into the nested Xwayland | Works, even though gamescope is built without libei. Delivers core and XI2 raw events (RawKeyPress, RawButtonPress, RawMotion). |
| End-to-end: typed `echo GAMELLM_INPUT_OK` into a headless konsole and saw it in the captured frame | Works. |
| VLM reads the frame back (qwen3.6:35b-a3b) | Misread it as `GAMALLM_INPUT_OK`. Its OCR is not reliable enough to trust exact text. |
| **gamescope stability** | **Segfaults** at start or teardown when PipeWire capture is involved. It happened on the NVIDIA GPU (in NVIDIA userspace libs) and once on the Intel iGPU. Each crash pops a DrKonqi notification. **This blocks further work.** |

### VLM latency, qwen3.6:35b-a3b (Q4_K_M, MoE with about 3B active parameters), one new 1280×720 frame per call (927 prompt tokens)
| Layers on GPU | VRAM | Prefill | Decode | About 80-token answer |
|---|---|---|---|---|
| All 41 | 20.5 GiB | 0.36 s | ~168 tok/s | **0.86 s** |
| 20 | 10.0 GiB | 35 s | ~18 tok/s | 40 s |
| 12 | 6.2 GiB | 39 s | ~14 tok/s | 46 s |

Takeaway: partial CPU offload makes image prefill impractical. The VLM must fit **entirely** in VRAM.
With the user's client taking about 7 GB, about 16 GB is left. This 35B MoE does not fit next to a game.
Next step is to benchmark a smaller VLM, about 8B, that fits fully in 10–14 GB.

## Usage
```
uv run python -m gamellm.phase0 smoke [--vlm MODEL]
uv run python -m gamellm.phase0 capture --seconds 10 --fps 10 [-- COMMAND...]
uv run python -m gamellm.phase0 bench-vlm --image shot.png --model MODEL [--num-gpu N]
uv run python -m gamellm.phase0 run --seconds 120 --every 10 -- COMMAND...
```
