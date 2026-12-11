# gamellm Roadmap

Status: **APPROVED 2026-12-11** (session S01) · Created 2026-12-11 · Progress is tracked in [§6](#6-progress-tracker)

## 1. Goal
A **general-purpose**, local, LLM-driven co-op player. It joins a game as another player with its own client on a
dedicated machine, sees the screen, acts only through the normal game interface (keyboard, mouse, controller), and
works with the human player.

**Satisfactory is the first use case**, not the scope. It was picked because it has no time pressure, so slow but
correct play still succeeds. First target task: *"Examine my factory and add a quartz line in a similar style."*

**Generality rule:** the core (C*) and platform (P*) layers must never reference a specific game. Anything
game-specific lives in a **game adapter** (Satisfactory is adapter #1: the S* components). Supporting another
game should mean writing a new adapter, not changing the core.

**Guiding principle: accuracy over speed.** Every action has an expected result, and that result is verified before the
agent moves on. Slow is fine, as long as the result is right.

**Long-term track: pure capture.** Mods are allowed for the proof of concept. The project still measures, at every stage,
how well screen-capture-only verification would have done, so the feasibility of "no mods" can be re-checked as models
and hardware improve. See [§5](#5-pure-capture-track).

## 2. Environment
| Role | Machine | Notes |
|---|---|---|
| Agent machine (target) | Windows 11, i9 14th gen, 128 GB RAM, RTX 3090 24 GB | Dedicated. Runs the AI's game client (Epic copy), the LLM server and gamellm. Normally headless: has a DisplayPort dummy adapter and Sunshine (virtual input; remote viewing through Moonlight). |
| Game server | Dedicated server (third machine) | Hosts the Satisfactory session. Server-side mods (FRM, and later the bridge mod's server part if needed) run here. No effect on AI performance. |
| Human player | User's own machine | Joins the dedicated server (Steam). Steam↔Epic crossplay with the AI client. |
| Dev machine | Linux laptop | Portable core builds and runs unit tests here. Windows builds run over SSH. |
| IDEs | CLion (gamellm C++), Rider (bridge mod, Unreal/SML) | Toolchain: MSVC (already installed for Rider/UE), CMake, Ninja. Dependencies: system packages on Linux, FetchContent fallback on Windows (D11). |

**What the agent machine's setup means in practice**
- **Display:** solved by the DP dummy adapter. The game renders to a real (virtual) monitor, so window capture behaves normally.
- **Watching the AI:** Moonlight shows the agent's screen live, which is useful for debugging and demos. While the agent is running, any Moonlight keyboard/mouse input competes with it, so the agent must pause on human input (P03 panic and pause handling).
- **Desktop session:** SendInput and window capture only work inside the logged-in interactive desktop session. Processes started over SSH run in a separate, non-interactive session, so gamellm must be launched *into* the desktop session (for example, through a scheduled task that SSH triggers). Auto-login must stay enabled, as it usually is for Sunshine hosts.
- **Input paths available:** SendInput (keyboard/mouse). Sunshine's virtual input driver may also allow a virtual gamepad, an option for smooth analog movement. Stage 1 checks which drivers are actually installed.

## 3. Components
Owner key: **U** = user writes it after reviewing the proposal; **C** = Claude (project files, tests, environment docs).
Unit tests for every U component are written by C.

### Core (portable; builds on Linux and Windows)
| ID | Component | What it provides | Depends on | Owner |
|---|---|---|---|---|
| C01 | Build system | CMake + presets, vcpkg manifest, test harness, warnings/sanitizers | none | C |
| C02 | Foundation | error/result type, logging, config loading, time utilities | C01 | U |
| C03 | Image | RGB(A) image type, crop/scale, diff metrics, PNG/JPEG encode | C02 | U |
| C04 | HTTP/JSON | thin HTTP client and JSON helpers (shared by LLM, FRM and bridge clients) | C02 | U |
| C05 | Platform interfaces | abstract `IScreen` (capture) and `IInput` (keyboard/mouse), so the agent never depends on Windows directly | C03 | U |
| C06 | LLM client | OpenAI-compatible chat completions: text and image parts, tool calls, timing stats | C03, C04 | U |
| C07 | Tool protocol | tool schemas, registry and dispatch, argument validation | C06 | U |
| C08 | Verification | `Verifier` interface. Sources: bridge mod, FRM, vision. Verdict plus confidence | C05, C06 | U |
| C09 | Agent step engine | step = action + expectation + verifiers; retry, replan, budgets, abort | C07, C08 | U |
| C10 | Run recorder | JSONL step log, screenshots, ground-truth snapshots (the dataset for §5) | C02, C03 | U |
| C11 | Player comms | channel to the human: CLI first, in-game chat later | C02 | U |
| C12 | Test fixtures | fake screen/input, mock LLM server, scripted fake game | C05, C06 | C |

### Platform (Windows)
| ID | Component | What it provides | Depends on | Owner |
|---|---|---|---|---|
| P01 | Window management | find the game window by process or title, focus, client rect, DPI | C02 | U |
| P02 | Capture | Windows.Graphics.Capture of the game window → `Image`; DXGI Desktop Duplication fallback | P01, C05 | U |
| P03 | Input | SendInput: keys, hold, relative/absolute mouse, release-all, panic hotkey; pause when human input is detected (e.g. over Moonlight) | P01, C05 | U |
| P04 | Self-test app | Notepad round trip: type a marker, capture, diff, then a vision check | P02, P03, C06 | U |
| E01 | LLM server and model selection | llama-server/Ollama on the 3090; benchmark with the game running; choose a model | C06, P02 | C (setup), U (bench app) |

### Game adapter #1: Satisfactory
| ID | Component | What it provides | Depends on | Owner |
|---|---|---|---|---|
| S01 | Mod environment | SML + FicsitRemoteMonitoring (FRM) on the dedicated server; SML on both clients (required to join a modded server); versions pinned | none | C (docs), user installs |
| S02 | FRM client | typed access to player pose, buildings and production | C04, S01 | U |
| S03 | Game state model | one snapshot built from FRM, and later the bridge mod | S02 | U |
| S04 | Movement and menu skills | `turn_to`, `walk_to`, `look_pitch`, build-menu open/select/close, each verified | C09, P02, P03, S03 | U |
| S05 | Trial harness | runs a skill N times; success rate; vision-only vs. oracle scoring | S04, C10 | U |
| S06 | Bridge mod (UE/SML) | **observation only**: pitch, aim hit point, build-gun state, hologram validity, exact building transforms, over local HTTP/WebSocket | S01 | U (Rider) |
| S07 | Placement skills | select buildable, position and rotate hologram, confirm, verify the placed transform | S04, S06 | U |
| S08 | Factory analysis | building list and layout conventions ("style") from FRM, bridge or save data | S03 | U |
| S09 | Planner | LLM + production math → a build plan as an ordered list of verifiable placements | C09, S08 | U |
| S10 | Task runner | carries out plans with checkpoints, progress reports to the player, recovery | S07, S09, C11 | U |

## 4. Stages
Each stage starts with a **review** (scope, interfaces and exit criteria confirmed, no open ambiguity) and ends when its
**exit criteria** are met. Stages 1 and 2 can run in parallel, and so can 4 and 5.

```mermaid
graph LR
  S0[Stage 0<br/>Foundations] --> S1[Stage 1<br/>Windows bring-up]
  S0 --> S2[Stage 2<br/>LLM + agent core]
  S1 --> S3[Stage 3<br/>Observer]
  S2 --> S3
  S3 --> S4[Stage 4<br/>Movement + menus]
  S3 --> S5[Stage 5<br/>Bridge mod]
  S4 --> S6[Stage 6<br/>Verified placement]
  S5 --> S6
  S6 --> S7[Stage 7<br/>Composite tasks]
  S7 --> S8[Stage 8<br/>Second game]
```

| Stage | Components | Runs on | Exit criteria |
|---|---|---|---|
| **0 Foundations** | C01–C05, C12 (fake screen/input) | Linux, then Windows | Builds warning-free with GCC/Clang (Linux) and MSVC (Windows). All unit tests pass on both. The Linux build uses only system packages (no downloads); the Windows build fetches only what is missing. |
| **1 Windows bring-up** | P01–P04, E01 | Windows | Notepad self-test passes 10/10. Satisfactory window captured at ≥ 2 fps. Input opens and closes the build menu, confirmed by frame diff. A model chosen that fits next to the running game, with benchmark recorded. |
| **2 LLM + agent core** | C06–C11, C12 (mock LLM, fake game) | Linux, then Windows | Agent finishes scripted tasks against the fake game and mock LLM in tests, including retry and abort paths. On Windows, a real-LLM Notepad task ("type X, verify by vision") succeeds. |
| **3 Observer** | S01–S03 | Windows + host | AI player pose read live from FRM. The agent answers N factory questions from FRM data correctly. Chat with the player works. |
| **4 Movement + menus** | S04, S05 | Windows | Each skill meets its success target over 20 trials (targets set at the Stage 4 review). Vision-only verifier scored against FRM. |
| **5 Bridge mod** | S06 | Rider/UE, Windows + host | Mod values match the game (checked by hand) in a multiplayer session (host + AI client). No gameplay changes. |
| **6 Verified placement** | S07 | Windows | Place a constructor at a target position and rotation within tolerance, 20 trials, success target set at review. |
| **7 Composite tasks** | S08–S10 | Windows | Builds "a platform with 4 constructors" from a natural-language instruction. Then a quartz-line plan in the user's style is approved by the user and built. |
| **8 Second game** | new adapter | Windows | Scope set at its review. A second game runs with **no changes to C\*/P\*** components, which proves the generality rule. |

### Prerequisites the user provides (needed by the stage listed)
| Needed by | Item |
|---|---|
| Stage 0 (Linux half) | System packages installed from the list in `docs/BUILDING.md` (written by C in Stage 0). Gentoo: `dev-cpp/nlohmann_json`, `dev-libs/spdlog`, `dev-libs/stb` (already installed), plus `dev-cpp/gtest` and `dev-cpp/cpp-httplib` (not yet installed). |
| Stage 0 (Windows half) | OpenSSH Server on the agent machine. CMake, Ninja, git; confirm the MSVC toolchain from the Rider/UE setup is present. |
| Stage 1 | Satisfactory (Epic) installed on the agent machine (display: the DP dummy adapter is already there). Auto-login kept on. Agreement on how SSH-launched runs reach the desktop session (C proposes a scheduled-task launcher). |
| Stage 3 | SML + FRM on the dedicated server, and SML on both clients (C writes the install and version-pinning guide). LAN access from the agent machine to FRM's port on the server. |
| Stage 5 | SML modding environment in Rider (custom Unreal Engine build + starter project). |

## 5. Pure-capture track
Runs alongside every stage from Stage 3 on. It is not a separate stage.
- Every verifier has a **vision-only** variant. Wherever FRM or the bridge mod gives ground truth, both run, and the vision verdict is scored (precision/recall per check type).
- The run recorder (C10) stores frame, action and ground-truth state for each step. This makes a reusable benchmark for future VLMs.
- After each stage, record vision-only scores in the tracker below. Re-run them whenever the model or hardware changes.

| Date | Model | Check type | Vision precision | Vision recall | Trials | Notes |
|---|---|---|---|---|---|---|
| none yet | | | | | | |

## 6. Progress tracker
Status values: `not started` → `in review` → `approved` → `in progress` → `done`

| Stage | Status | Review session | Completed | Notes |
|---|---|---|---|---|
| Roadmap | done | [S01 2026-12-11](sessions/2026-12-11-s01.md) | 2026-12-11 | Approved; D1–D11 |
| 0 Foundations | in review | [S01 2026-12-11](sessions/2026-12-11-s01.md) | | Q1–Q10 answered; conventions set; Stage 0 proposal next |
| 1 Windows bring-up | not started | | | |
| 2 LLM + agent core | not started | | | |
| 3 Observer | not started | | | |
| 4 Movement + menus | not started | | | |
| 5 Bridge mod | not started | | | |
| 6 Verified placement | not started | | | |
| 7 Composite tasks | not started | | | |
| 8 Second game | not started | | | |

## 7. Decision log
| # | Date | Decision | Status |
|---|---|---|---|
| D1 | 2026-12-11 | Pixel-only factory building on local hardware is not realistic today. Take the hybrid route: structured state for verification, VLM for perception and planning. | accepted |
| D2 | 2026-12-11 | Dedicated Windows agent machine (3090). Linux gamescope-headless route dropped (driver/compositor crashes; see prototype findings). | accepted |
| D3 | 2026-12-11 | C++, with CMake + vcpkg. CLion for gamellm, Rider for the bridge mod. Python prototype archived in `prototype/`. | accepted |
| D4 | 2026-12-11 | Mods (SML, FRM, custom bridge) are fine for the proof of concept. Pure-capture feasibility is tracked continuously (§5). | accepted |
| D5 | 2026-12-11 | Ownership: user writes `src/` and mod sources; Claude writes project files, unit tests and docs. Each stage starts with a review. | accepted |
| D6 | 2026-12-11 | The bridge mod is **observation-only**. Every in-game action goes through normal keyboard/mouse input. | accepted |
| D7 | 2026-12-11 | The VLM must fit entirely in VRAM next to the game (CPU offload measured about 40× slower on image prefill). | accepted |
| D8 | 2026-12-11 | gamellm is general-purpose. Satisfactory is adapter #1. Core and platform layers stay game-agnostic (generality rule, §1). | accepted |
| D9 | 2026-12-11 | Environment: the game runs on a dedicated server (third machine). The agent machine is headless with a DP dummy adapter and Sunshine/Moonlight. | accepted |
| D10 | 2026-12-11 | Stage 8 (a second game adapter) as the generality proof. | accepted |
| D11 | 2026-12-11 | Dependencies: CMake **lists them and finds them with `find_package`**; on Linux the system administrator installs them from distro packages and the build never downloads anything. On Windows (`GAMELLM_FETCH_DEPS`, on by default for WIN32), anything not found is fetched with FetchContent at pinned versions. No vcpkg for now. | accepted |
| D12 | 2026-12-11 | Code conventions: C++23; `std::expected` for expected failures; GoogleTest/GoogleMock; nlohmann-json, cpp-httplib, spdlog, stb; static libs `gamellm_core` / `gamellm_platform_win` / `gamellm_<game>`; namespaces `gamellm::core` / `::platform` / `::sf`; RGBA8 images; JSON config; PascalCase types and variables, camelCase functions, `.hpp`, Allman braces (see [CONVENTIONS.md](CONVENTIONS.md)). | accepted |

## 8. Risks
| Risk | Impact | Mitigation |
|---|---|---|
| SML/FRM versions break on game updates or differ across host and clients | Stages 3+ blocked | Pin versions; keep the install guide current; one place lists the versions in use. |
| FRM pose updates are coarse or delayed | Movement skills overshoot | Measure the update rate in Stage 3; move the bridge mod earlier if it is too slow. |
| VLM fitting next to the game in 24 GB is too weak | Planning and vision checks are poor | Benchmark candidates in Stage 1; rely more on structured state; a stronger model can be swapped in behind C06. |
| Windows focus or input issues (UAC prompts, notifications, focus stealing) | Input lands in the wrong window | P01 checks focus before every input batch; panic hotkey; disable notifications on the agent machine. |
| Unreal raw-input or mouse-capture quirks with SendInput | Mouse-look fails | Checked early in the Stage 1 exit criteria; fallbacks are tuning absolute vs. relative motion and a virtual HID driver. |
| Building a C++ save parser is a large job | Stage 7 slips | Prefer FRM or bridge data for layout; decide at the Stage 7 review. |
| Processes started over SSH can't see the desktop (Windows session isolation) | Remote test runs can't capture or send input | Launch through a scheduled task in the interactive session; settle the launcher in Stage 1. |
| A Moonlight user and the agent send input at the same time | Inputs collide; the agent's checks fail confusingly | Detect human input and pause the agent; treat a Moonlight connection as "human present". |
| Satisfactory-specific assumptions leak into the core | Generality lost; Stage 8 needs a rewrite | Generality rule (§1); code review checks that C*/P* never include S* headers; CMake enforces it (core doesn't link the adapter). |
