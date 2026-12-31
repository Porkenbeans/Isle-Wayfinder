# Isle Wayfinder

An offline Windows navigation companion for **The Isle: EVRIMA / Gateway**. Press **M** to update your position and open the full map, or **Tab** to update the mini-map as you play.

This repository contains the source and tests. [Build and install Wayfinder](#local-build) to create the desktop shortcut. The first build downloads the community survey and generates the local atlas. Survey files, packaged binaries and personal settings are excluded from Git.

Launch **Isle Wayfinder** on the desktop and play in **borderless** mode. The mini-map floats over the active game and lets mouse clicks pass through. The desktop window can be left open or hidden with **Esc**. Double-click the shortcut again or click the compass in the system tray to restore it. The desktop window’s **X** or **Exit Wayfinder** in the tray quits the companion.

## Find yourself

- **Open Tab as usual.** Wayfinder automatically finds the Asset Location field and reads Lat and Long. No setup, clicking, or copying is necessary. It checks the small field while the panel is visible and finds it again if the layout moves. This is on by default, including when upgrading from the original unconfigured build.
- **Press M on its own.** With **Refresh on M** enabled (the default), Wayfinder checks for a visible location before showing the full map. If needed, it taps Tab in the focused game, reads the panel, then taps Tab again to close a panel it opened and recognized. A panel you already had open stays open. Expect a brief glimpse of Tab. A successful reading updates both maps and the trail. The full map keeps your zoom.
- **If the scan fails**, the map still opens with the previous reading and its original age, or no marker if there is no reading yet. If the game blocked Tab or the panel couldn't be identified, Wayfinder avoids a blind second tap. Check the panel when you return. **Settings → Refresh on M** disables these taps independently of normal Tab scans. Pausing **Automatic Tab scan** pauses both.
- **Optional fallback:** click the Asset Location coordinates in game to use Copy Location, or use **Paste** in the map. You can pause **Automatic Tab scan** in Settings.
- **Accuracy:** the centre dot shows the **last reading**, not continuous GPS. Its age appears below the mini-map; the dot goes grey and dashed after one minute. Check the first scan against the game, especially minus signs. Click the coordinates for a direct update if the HUD is hard to read. No position is inferred from movement between readings.

## Controls

| Key / action | Result |
| --- | --- |
| **Tab** | Normal EVRIMA panel. Wayfinder locates and reads your position automatically. |
| **M** | Refresh your position and open the full map when EVRIMA is active. Press again or **Esc** to return. Change to **Alt+M** in Settings if you use M in game chat. Refresh follows the selected shortcut; release Alt or Ctrl promptly for the Tab tap. |
| **F8** | Show or hide the mini-map. Choose corner, size, view radius and opacity in Settings. |
| **F9** (optional) | Override the first area checked on an unusual HUD. **Esc** cancels. Remove an override with **Settings → Use automatic area**. |
| **Mouse wheel / drag / double-click** | Zoom around the pointer, pan, or zoom in. |
| **Right-click / click an icon** | Set or replace the persistent waypoint. **Clear** removes it. The dashed line is a direct bearing, not a walkable route. North is up. |
| **Search** | Type a region, landmark, water source, animal or plant. Choose a match to mark and zoom to it. Matches of the same name are sorted by distance from your last position, or map centre before the first fix. |
| **Space / Home** | Follow your position or fit the island. |
| **Ctrl+V** | Paste coordinates into the map when the search field is not focused. |

The map layers are **survey references**, not server activity. Migration boundaries are possible zones; resources and animals may not be present. Zoom in for individual labels and hover for distance. Trail lines connect your recorded fixes. **Settings → Clear position & trail** is useful after respawning.

## Local operation

Wayfinder uses the Windows foreground application name, normal OS shortcuts, the game's copied coordinate text and local Windows OCR. It does not modify or open the game process, install anything in Steam or use an online map service. The optional map refresh sends only Tab, only in response to the map shortcut while the same game window is in front. It waits for modifier keys to be released and cancels on focus loss. Ordinary Tab scans observe your own keypress without intercepting it.

Wayfinder searches the upper portion of the game panel, then checks just the detected coordinates until they disappear. The optional F9 picker briefly holds the visible game frame in memory. No screenshots or clipboard history are written. Preferences, a saved waypoint and any manual override live in `%LOCALAPPDATA%\IsleWayfinder\settings.json`. Auto-detected areas, position and trail are memory-only. Check the rules for map overlays on your server.

If the HUD is missing, switch to borderless mode, focus the game and try F8. Keep the full game window on one monitor when selecting the scan area. Automatic scans require Windows OCR with a supported language installed (tested with English). If Windows OCR is unavailable, the game's built-in **Copy Location** route works independently.

## Map credits

Terrain and hydrography are locally styled from **Coco.N’s [VulnonaMAP](https://vulnona.com/game/map/)** community Gateway survey, chart revision **27 Dec 2026** for EVRIMA 0.22.x. Place names, roads, resources and zone measurements come from the same contributors, including hunor.exe’s zone survey. See the [map notes](https://vulnona.com/game/map/update.html). The field chart is approximate and changes with game updates. Coast rings are decorative, not depth measurements. The Isle and its underlying game imagery belong to Afterthought LLC. Unofficial personal companion; no affiliation. Do not redistribute the cached survey or package without the relevant permissions.

## Local build

Use Windows x64 with the Python 3.12 launcher (`py -3.12`) and PowerShell. The first build needs an internet connection. Run one of these commands from the repository root:

```powershell
.\build.ps1                  # make the dist folder, then run packaged self-test
.\build.ps1 -Install         # install to LocalAppData\Programs and add desktop shortcut
.\build.ps1 -OverlaySmoke    # interactive test with a synthetic window; no game needed
```

If the installed copy is running, `-Install` updates the desktop shortcut to a separate copy without interrupting the current session. Choose **Exit Wayfinder** in the tray and relaunch from the desktop shortcut to switch builds. Settings and the saved waypoint are shared.

The first build creates `.venv`, obtains build dependencies and caches the community survey. `-RefreshSurvey` deliberately downloads the chart and data again. Check that the publisher still uses the expected version and bounds before doing so. The runtime requires no Python installation or network. `Isle Wayfinder.exe --self-test` checks bundled map rendering and runs a synthetic negative-latitude sample through native Windows OCR. Its report is `%LOCALAPPDATA%\IsleWayfinder\self-test.json`.
