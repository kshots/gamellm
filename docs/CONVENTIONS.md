# gamellm Code Conventions

Status: **approved 2026-12-11** (S01).
These rules are enforced by `.clang-format` and `.clang-tidy`, written in Stage 0 by Claude.

## Language
- **C++23.** Minimum compilers: GCC 14, Clang 18, MSVC 19.40 (VS 2022 17.10).
- **Errors:** expected failures (I/O, network, timeouts, failed checks) return `std::expected<T, gamellm::core::Error>`.
  Exceptions are only for programmer errors and broken invariants, and must not cross module boundaries.
- **Ownership:** values and `std::unique_ptr` by default. `std::shared_ptr` only when ownership really is shared. No raw `new`/`delete`.
- **Headers:** `#pragma once`. Include what you use.
- **Includes:** external libraries and the standard library use angle brackets (`#include <nlohmann/json.hpp>`, `#include <vector>`); in-project headers use quotes (`#include "core/Image.hpp"`).

## Naming
| Element | Style | Example |
|---|---|---|
| Types (class, struct, alias) | PascalCase | `FrameGrabber`, `LlmClient` |
| Interfaces (pure abstract) | `I` + PascalCase | `IScreen`, `IInput` |
| Functions and methods | camelCase | `captureFrame()`, `sendKey()` |
| Variables: locals, parameters, members | PascalCase | `FrameCount`, `Timeout` |
| Booleans (any variable) | `b` + PascalCase | `bIsFocused`, `bRetryOnFail` |
| Enums | `enum class`, PascalCase type and values | `enum class MouseButton { Left, Right }` |
| Constants (`constexpr`, `static const`) | PascalCase | `constexpr int MaxRetries = 3;` |
| Template parameters | PascalCase, `T` prefix when generic | `template <typename TValue>` |
| Namespaces | lowercase | `gamellm::core`, `gamellm::platform`, `gamellm::sf` |
| Macros (avoid them) | `GAMELLM_` + UPPER_SNAKE | `GAMELLM_ASSERT` |
| Files | PascalCase, named after their main type | `FrameGrabber.hpp`, `FrameGrabber.cpp` |
| Unit tests | `<Type>Tests.cpp` | `FrameGrabberTests.cpp` |

No Hungarian prefixes other than `I` (interfaces) and `b` (bools). No `m_`, no trailing `_`, no `p` for pointers.

### Watch out: types and variables share PascalCase
Unreal avoids this collision with type prefixes (`FImage`). We don't use those prefixes, so:
**a variable must never have exactly the same name as a type in scope.**
```cpp
Image Image = capture();   // compiles, but from here on `Image` means the variable,
Image Other;               // so this line fails: "Image does not name a type"
Image Frame = capture();   // ✅ use a name that describes the role
```
`.clang-tidy` can't fully catch this, so it is checked in review.

## Formatting
- **Allman braces** for namespaces, classes, functions and control blocks. 4-space indent, no tabs.
- Column limit 120.
- Pointer and reference bind to the type: `const Image& Frame`, `Image* Target`.
- Single-statement `if`/`for`/`while` bodies don't need braces. Multi-line bodies always have them.
- Include order: own header, a blank line, project headers, a blank line, third-party, a blank line, standard library.

## Layout
```
CMakeLists.txt  CMakePresets.json  cmake/        project files (Claude)
src/core/       gamellm_core: portable, game-agnostic           (user)
src/platform/win/  gamellm_platform_win: Windows only           (user)
src/games/satisfactory/  gamellm_satisfactory: adapter #1       (user)
apps/           executables                                     (user)
tests/          mirrors src/; GoogleTest/GoogleMock             (Claude)
docs/           roadmap, conventions, sessions, building        (Claude)
```
Public headers sit next to their sources and are included as `"core/Image.hpp"` (the include root is `src/`).

## Documentation
Doxygen-style comments, written in **headers** on the declarations. `.cpp` files only get comments for non-obvious implementation details.
- Block form `/** ... */` before a declaration; `///<` after a member for short trailing notes.
- Tags: `@brief` (required on every public type and function), `@details`, `@param`, `@tparam`, `@return`,
  `@note`, `@warning`, `@see`. For `std::expected` returns, `@return` describes the value **and** the error cases.
- Every file starts with a `@file` block giving its one-line purpose.

```cpp
/**
 * @file Image.hpp
 * @brief RGBA8 image type and basic pixel operations.
 */

/**
 * @brief Encodes the image as PNG.
 * @details Uses stb_image_write; output is a complete PNG file in memory.
 * @param Source Image to encode; must not be empty.
 * @return PNG bytes, or Error{ErrorCode::InvalidArgument} if @p Source is empty.
 */
[[nodiscard]] std::expected<std::vector<std::uint8_t>, Error> encodePng(const Image& Source);

struct Rect
{
    int X = 0;      ///< Left edge in pixels.
    int Y = 0;      ///< Top edge in pixels.
};
```
