# Bird farm for Hyprland

[Steam's Subscriber Agreement, section 4C](https://store.steampowered.com/subscriber_agreement/#4) prohibits gameplay automation, including macros. [Elden Ring's EULA, section 4(b)](https://store.steampowered.com/eula/1245620_eula_0) prohibits circumventing security measures. Offline play does not guarantee permission or protection from penalties. This program does not check, change or bypass Easy Anti-Cheat, change network settings, modify the game or access saves.

## Screen-guided loop

Run these commands in the folder containing this guide. The runner uses local OpenCV and Tesseract. The default foreground mode sends keyboard and mouse input through ydotool. [Controller mode](#controller-mode) uses a virtual Xbox gamepad. It makes no model or API calls. The launcher installs missing Python packages and fetches a checksum-verified English OCR model on first use.

```sh
./bird check
./bird farm --loops 1
```

1. Start near **Palace Approach Ledge-Road** on the path between the ground just behind Grace and the ledge, or in that Grace's menu. Use the calibrated bow, arrows, mouse sensitivity, English HUD and 16:9 view. Keep the rune total visible.
2. Focus the game, then press and release **F8**. Keep other controls idle. At startup the runner looks down and turns toward the calibrated west-northwest heading. It matches natural terrain against eight reference views and excludes red stains and bright glows from the feature search. It makes short corrections and checks its location after each one. It must recognize the Grace position and rest prompt before beginning the loop. At the ledge it checks the rock tip and nearby surface texture. No player message is required. If the ground is unfamiliar it stops.
3. It aligns the tree, matches the bird against local patrol samples and checks the scope before a full draw. It looks for the health bar after release. If that is absent, it retries once only when the bird looks stationary in the opening.
4. It starts back as soon as it detects sustained descent below the lip. An uncertain fall gets a short observation window. It checks the rest prompt, resets and reads the balance twice after standing. Three consecutive resets without a gain stop the run. A lower or unreadable balance stops it immediately.
5. **F10 stops the runner.** It releases held controls and leaves a STOP file. Return to Grace manually, then run `./bird farm --loops 1 --resume` and press F8 to clear the stop. Loss of focus, window changes and uncertain positioning also stop the runner. A stop can leave the character on the ledge.

Choose one stopping condition. With no limit specified the runner makes one attempt.

- `--runes 3000000` stops when the confirmed **total balance** is at least 3,000,000. Existing runes count. The last payout can carry the balance over the target. Each reset logs the confirmed balance and session gain. If the visible balance already meets the target, the runner exits before moving. When starting in the Grace menu it checks the balance after standing, before heading to the ledge.
- `--loops 10` makes ten attempts.
- `--minutes 120` finishes the current attempt when the time expires.

To run to a balance of three million in background controller mode, use the following command and press **F8** with the game visible fullscreen.

```sh
./bird farm --controller --background --runes 3000000
```

The target has no time limit. F10, ammunition checks, visibility guards and other safety stops still apply. If a run stops early, use the same total when restarting.

Supervise the run. Initial movement is timed, so frame stalls, equipment changes, camera settings, obscured terrain or a changed starting position may cause failure or a fall. It cannot retrieve dropped runes. For an unexpected stop, check the character before restarting.

Both runners check the **first arrow slot** after resting, before leaving Grace. Keep its count visible. If the slot is empty or unreadable, the farm stops at Grace and asks you to check your arrows. It skips a follow-up shot if it cannot confirm arrows remain, then returns to Grace so the equipped stack can refill from storage. The HUD count covers the equipped stack only. The farm never switches to the second slot or assumes a reserve quantity.

The calibration directory contains reference crops, terrain feature descriptors and normalized patrol samples from this machine. Live runs keep images in memory. Both modes require Hyprland, grim, Tesseract and keyboard read access. The keyboard runner also requires working ydotoold. It uses W/S for movement, E to rest, Q to leave and the right and left mouse buttons to scope and draw.

## Controller mode

Use the same location, equipment and HUD as above. The virtual gamepad requires write access to `/dev/uinput`. Run `./bird check` to check access. You can leave the physical controller disconnected. Controller mode works without ydotoold.

1. Put Elden Ring fullscreen on either 16:9 display **before arming**. Keep the whole game visible, including the compass and rune counter. Leave the character near Grace or in its menu.
2. On your work display, run a one-attempt check and briefly hold **F8**. You can keep focus on that display.

   ```sh
   ./bird farm --controller --background --loops 1
   ```

3. Confirm the return to Grace and the reported rune gain. For a timed session, run the following command and arm again with **F8**.

   ```sh
   ./bird farm --controller --background --minutes 180
   ```

**F10 stops from either display.** After an F10 stop, check the character, return to Grace and add `--resume` to the command before arming again. Switching away from the game's workspace, opening a special workspace over it, moving or resizing the game, or leaving fullscreen stops background play. Keep overlays and notifications off the game. Hyprland's window information cannot detect every obstruction. Omit `--background` for a controller run that requires focus. Background mode requires `--controller`.

The runner reads keyboard hotkeys without grabbing them. It sends only gamepad events, leaves focus alone and never moves the desktop pointer. **Gamepad events are global.** Other applications may respond, including apps with gamepad shortcuts or controller-to-mouse mappings. Close those apps or disable those mappings first. Keep the physical pad idle. Wine or Steam Input may assign the virtual pad to another player, and some configurations pause or ignore input while unfocused.

The default Xbox layout uses Y to rest, B to leave, LB to scope and RB to draw. The camera starts looking down as the character stands. At Grace, a strong local terrain match can skip comparisons with distant sections of the path. The movement and compass checks still apply.

On the way to the ledge, the controller tilts the camera down during the last 0.4 seconds of the walk. It still checks the tip and the surrounding rock before taking any corrective step. The return heading aims closer to the middle of the path to reduce sideways corrections after the next reset.

The controller prefers the original opening. If the bird has passed it, the runner can aim at two later points on the same outbound pass without moving the character. It checks motion across multiple frames, chooses the next opening with enough time to aim, then checks the tree alignment, bird movement and scope again before drawing. If both opportunities pass without a strong match it waits for the original opening on the next patrol. The stationary retry is only calibrated for the original shot. After either backup shot the controller aims directly at the view used to watch for the fall.

The log reports the starting patrol phase and the wait before drawing. `realigning for crossing 2` and `realigning for crossing 3` identify the two backups. Phase values are positions in the recorded patrol, not elapsed wait times.

Camera speed, stick settings and frame rate affect calibration. The runner verifies the return path at the ledge. While running back, it watches for **Rest at site of grace**. On the first match it releases the stick and presses Y immediately. Other Y prompts do not qualify. It checks the terrain and adjusts position after standing for the next approach. It aligns the tree with short stick movements before the crossing, shifts the patrol search area with the tree, and checks the scope again before the 1.25-second draw. It uses the same post-reset rune checks as the keyboard runner. Supervise each run.

## Read-only watcher

Run `./bird watch`, focus Elden Ring and keep the lower-right rune counter visible for a few seconds. Play as usual. Keep the camera steady looking across the lake with the bare tree in the upper middle of the screen. After the payout, leave the total visible for three seconds. Press Ctrl+C in the terminal to stop. The watcher can follow a visible fullscreen game on a second monitor while your controller is active. Hiding that workspace stops it.

Watch uses two small screen regions. It looks for a moving silhouette against the red water, skips areas with heavy tree cover and sends a desktop notification when it sees a possible opening. Movement, lighting and branches can fool it. It reads the rune balance with Tesseract and counts increases after three matching readings. Other rune sources count too. It cannot tell whether a hit landed. It opens no input devices and does not save frames. The first launch fetches a checksum-verified English OCR model if missing.

## Optional manual practice timer

Run these from the folder containing this guide. The launcher uses a local Python environment with evdev. It needs Hyprland, grim and permission to read Linux input devices. Recorded playback also needs write access to /dev/uinput.

```sh
./bird check
./bird practice --loops 10
```

1. Go to **Palace Approach Ledge-Road** in Mohgwyn Palace. Sit at the Grace and leave its menu open with the top row highlighted. Let the screen settle.
2. Focus Elden Ring and briefly hold **F8**. Give the tool one second to learn the menu. The shortcut uses your keyboard even if you play with a controller.
3. Leave the menu. From a safe position on the ledge, draw the big bird across the ravine toward you with one ranged hit. Wait until you see the rune payout before resting at the same Grace. Leave the menu open for two seconds between runs. [PC Gamer's location guide](https://www.pcgamer.com/elden-ring-rune-farm-guide/) shows the spot.
4. Repeat manually. **Hold F10 to stop**. The tool also stops when it notices the game lost focus or changed position or size. You have three minutes to start and two minutes per cycle.

For an estimate, add `--gain 11038` to the practice command, substituting the actual gain you see for one success. The counter measures menu returns. It cannot tell if the bird fell, read your rune balance or detect a missed shot.

## Recording and replay

Replay is for a permitted offline environment only. Avoid using it on Steam. The `--offline` option records your confirmation for that invocation only. It cannot verify your session or make a prohibited macro safe.

- Run `./bird record` for keyboard and mouse or `./bird record --pad` for a single Xbox-compatible controller. Follow steps 1–3 above once. Use the same equipment, camera orientation and settings you plan to use again. Allow extra time for animations. At the same open menu, release all controls, wait two seconds and hold **F8** again to save. F10 cancels.
- Run `./bird inspect` to check the saved duration, device and event count. A successful new recording replaces the previous route.
- Where allowed, `./bird play --offline` replays one attempt after F8. Watch it closely. Hold F10 until it stops if anything drifts. A bounded repeat uses `./bird play --offline --loops 3` with a maximum of 99. Spend valuable runes first. Timing errors can walk your character off the cliff.
- If Steam Input or Wine assigns the virtual controller to another player, playback may do nothing. Mouse acceleration, camera changes and frame timing can change the route. For consistent movement prefer keyboard camera bindings. Re-record if controls or resolution change. Never leave it unattended.

The tool checks visual similarity to a small portion of the menu at the start and end of each attempt. During a long enough recorded pause it also checks that the menu has gone away. A mismatch stops playback. This heuristic can miss changes or reject a valid menu.

## Local data and tests

The only saved route is `route.json` beside the launcher. It contains timed gameplay inputs and a list of edge positions from the left side of the menu. Images are discarded. Recording filters for supported controls, but could capture gameplay keys you type into an overlay. Keep overlays closed. Only use your own recordings.

Run `.venv/bin/python -m unittest -v` after `./bird check`. The tests use simulated windows, input devices and menu frames. They never drive Elden Ring.
