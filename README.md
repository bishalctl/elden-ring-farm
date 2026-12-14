# Elden Ring Farm

Local Python and OpenCV tools for Elden Ring on Linux under Wine or Proton. Each farm lives in its own directory and includes its own launcher, calibration data and tests.

## [Bird farm](bird-farm/README.md)

At Palace Approach Ledge-Road, the bird farm uses terrain matching to locate the ledge, follows the patrol through a gap in the branches and checks the rune counter after resting. Use foreground keyboard and mouse controls or a [virtual controller](bird-farm/README.md#controller-mode) to keep the game visible fullscreen while working on another display. A read-only watcher is also available. No cloud inference is required.

The current calibration targets Hyprland, a 16:9 game view and the English HUD. You need Python 3, uv, grim and Tesseract. See the [setup and controls](bird-farm/README.md) for input permissions, limitations and the emergency stop.

```sh
cd bird-farm
./bird check
.venv/bin/python -m unittest -v
```

These commands check dependencies and run simulations. They send no gameplay input.

[Steam's Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/#4) prohibits gameplay automation. Account penalties and loss of in-game progress are possible. Use automated input only where permitted. This project does not access game memory, modify saves or interfere with Easy Anti-Cheat.
