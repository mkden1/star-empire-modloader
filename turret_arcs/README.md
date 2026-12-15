# Turret arc range

Shows every turret's firing arc to scale, out to the distance it really reaches: a switch on the Turret Layout, and the Turret Control panel's ARC OVERLAY in flight.

## What it does

- The game's Turret Layout draws each mount's arc as a small fan of one fixed size, so you see the angles but not how far each turret reaches. This mod adds a **LAYOUT | ARC RANGE** switch in the corner of the ship canvas. **ARC RANGE** replaces the canvas and the lists beside it with a top-down view drawn to scale: each loaded turret's arc at the reach the server reports for it (controllers and plugins already counted), over rings of round distances, with the ship's nose up.
- Arcs are blended, so where several turrets cover the same ground the colour builds up, and a gap in your cover is plain dark space. Each arc carries its mount number in the same colour as its row in the list.
- Move the cursor over the view and a **tooltip** follows it: the damage per second of every turret that reaches that point added up, then a line per turret (its colour, number, weapon and damage, biggest first), with the bearing and distance under the cursor. Over a point nothing reaches it says so.
- The list on the right names every turret with its reach. Hover a row to light its arc and read its reach, arc width, facing and damage; click a row to hide or show that arc (**SHOW ALL** brings them back).
- **Colours:** every turret has its own colour, shown in its list row, its arc and its number. Click the colour square of a row to open a small picker: click a colour to use it, or **DEFAULT** to go back to the standard one. Colours are kept per ship (mount numbers mean different turrets on different hulls) and are used in the flight arcs too.
- The mouse wheel zooms (over the list it scrolls); **FIT** goes back to showing the farthest edge.
- Mounts with no weapon have nothing to draw and are only counted. The numbers follow the live turret state, so the view changes as the server sends new stats.
- **In flight**, switching the Turret Control panel's **ARC OVERLAY** on ([P]) also draws every loaded turret's arc out to its real range, over the game's own short arc lines: the two edges, the far edge as a curve, a full ring for an all-round mount, each in its turret's colour (a little dimmer than in the arc view). The reach is written once for each distance, with how many turrets share it ("10,447 x4"); when that arc is off screen (zoomed in) the label sits at the screen's edge along the arc's centre line with a ">" to say it goes on. Zoom out to see the whole thing. It follows the game's own switch, is not drawn while docked, and greys out when the turrets are switched off.
- **Tooltip in flight:** with ARC OVERLAY on, the cursor shows the same damage tooltip for the point of space under it (nothing where no turret reaches, nothing over a panel, window or the galaxy map). The **FLIGHT TIP: ON / OFF** button in the corner of the arc view switches that off.
- It is display only: nothing is sent or changed. **LAYOUT** is the game's own screen, untouched, and drag and drop, controllers and Remove All work there as before (the arc view is look-only, so go back to LAYOUT to change a fit). The switch remembers which view you left open for as long as the client runs.

## Using it

- Open the Turret Layout (the turret panel's layout button), click **ARC RANGE** in the top right of the ship canvas, and **LAYOUT** to go back.
- In flight, turn **ARC OVERLAY** on in the Turret Control panel (or press P).

## Settings

- `STAR_EMPIRE_NO_TURRET_ARCS=1` turns it off.
- `turret_arcs.json` in the client's folder keeps the colours you picked (per ship type and mount number, as `[r, g, b]`) and `flight_tooltip`. The picker and the FLIGHT TIP button write it; you can also edit it by hand while the client is closed. A missing or broken file means the defaults.

## Needs

Nothing else.

## Under the hood

- Patches the game's `Client.py` (3 hunks, all added lines: the import, one line that filters the frame's events, and the install call at the end of the file).
- Code: `turret_arcs.py` (the switch, the view, the picker, the tooltips, the clicks), `turret_arcs_model.py` (the geometry: mounts from the server's hardpoints, wedge outlines at real scale, rings, which mounts reach a point; pure, no pygame) and `turret_arcs_settings.py` (the colours and the tooltip switch, saved on a background thread so a save never holds up a frame).
- The flight arcs run after the game's `SolarSystemWindow._draw_turret_aim_overlay`, on the window class (not the mixin) because `range_rings` wraps that method there too: two wrappers on one class chain in either install order. Each mount is placed with the game's own formula for its overlay (the hull offset turned with the ship); the arcs are lines drawn straight on the screen, so they cost almost nothing, and an arc bigger than the screen is not drawn as a curve.
- A function runs after the game's `RenderMixin._draw_turret_layout`, found by name, so there is no anchor in the game's drawing code. It works out where the game's canvas and sidebar are the way the game does (it keeps neither), paints over both while ARC RANGE is up, and empties the game's own hit lists for that frame so nothing under the view can be clicked or dropped on. The presses on the switch and the view's controls are taken from the frame's events before the game sees them, and act when the mouse is released on what it went down on.
- The flight tooltip turns the cursor into the ship's frame (the inverse of the mount placement) and asks the same reach test the arc view uses; it skips the frame when the game's window manager says the cursor is over one of its panels. Its text lines are cached, so moving the cursor costs one filled rectangle and a few blits.
- The arcs are drawn on one cached layer (each on its own scratch layer first, so they blend), rebuilt only when the zoom, the shown turrets, the lit one or the turrets themselves change.
- Every hook is total: an error switches the view off for the session (logged once) and the game's layout carries on.
