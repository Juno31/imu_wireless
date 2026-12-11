# Connection schematic (README picture)

`connection_schematic.svg` and `.png` are the GUI's step 1 *Connection check · live pin-out* drawing
(`host/static/connections.js`) in the state where every part is connected. They are not drawn by hand:
`render.js` makes them from the GUI itself.

```
node docs/connection_schematic/render.js      from the repository's top folder
```

It needs Python with numpy (the server), Node and Playwright with Chromium. It starts `host/server.py` with
`--sim --sim-delsys --sim-emg-sensors 6 --sim-gopro 3 --sim-gopro-wifi` on port 8797 with a temporary data folder
(deleted afterwards), names the six EMG sensors LES_R, LES_L, MF_R, MF_L, OB_R, OB_L, runs the simulated GoPro WiFi
setup for a network called "lab WiFi", opens the GUI in headless Chromium and waits until the drawing says
ALL CONNECTED. It then copies the `<svg>` with every CSS style written into attributes (no classes or CSS variables
left), adds the card background and embeds the GUI's Geist fonts (SIL Open Font License, `host/static/fonts/OFL.txt`),
so the file shows the same in any browser and on GitHub. The PNG is that SVG drawn as an image at twice the size.

Run it again after a change to `connections.js` or `connections.css`, so the README shows the current drawing.

## What differs from the simulator's own view

Four simulator details are changed before the GUI draws, so that the picture shows what the real system shows. They
change only the drawing's copy of the status, nothing in the server:

1. The simulated bridge reports mode `sim` (badge SIM); a real bridge on a router reports `sta` (badge WIFI).
2. The simulated IMUs report at 111.1 Hz (`sim_board.py`); they are drawn at the board's expected frame rate, 100 Hz.
3. The simulator answers the IMU scan without an address (drawn "0x4A / 0x4B"); the IMUs are at 0x4A (CLAUDE.md,
   hardware).
4. The simulated cameras' addresses (127.0.0.1 and a port) are left out of the camera boxes.

The other values (battery 87 %, 5 GHz, camera names GoPro 0001 to 0003) are the simulator's.

## Checks the script makes (it writes nothing if one fails)

- The drawing's status pill says ALL CONNECTED, and no part or wire has a state other than ok.
- No badge says OFFLINE, NOT ..., NO ..., SIM, LOST, DROPS, EXCLUDED, OFF or "—".
- Six IMU boxes (T1 T7 T12 L3 L5 S2), six EMG sensors and three cameras are drawn.
- The SVG has no CSS variables, classes, links, external URLs or 127.0.0.1 addresses.

Checked on 2026-12-11 in the cloud container (Chromium from Playwright): the SVG served with GitHub's raw-file
Content-Security-Policy (`default-src 'none'; style-src 'unsafe-inline'; sandbox`) and shown as `<img>` drew with the
embedded fonts. Not checked on github.com itself before the merge.
