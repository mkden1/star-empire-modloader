# Turret arc range

A switch on the Turret Layout that shows every turret's firing arc to scale, out to the distance it really reaches.

## What it does

- The game's Turret Layout draws each mount's arc as a small fan of one fixed size, so you see the angles but not how far each turret reaches. This mod adds a **LAYOUT | ARC RANGE** switch in the corner of the ship canvas. **ARC RANGE** replaces the canvas and the lists beside it with a top-down view drawn to scale: each loaded turret's arc at the reach the server reports for it (controllers and plugins already counted), over rings of round distances, with the ship's nose up.
- Arcs are blended, so where several turrets cover the same ground the colour builds up, and a gap in your cover is plain dark space. Each arc carries its mount number in the same colour as its row in the list.
- Move the cursor over the view and it reads out the bearing and distance under it, which turrets can hit that point and the damage they add up to.
- The list on the right names every turret with its reach. Hover a row to light its arc and read its reach, arc width, facing and damage; click a row to hide or show that arc (**SHOW ALL** brings them back).
- The mouse wheel zooms (over the list it scrolls); **FIT** goes back to showing the farthest edge.
- Mounts with no weapon have nothing to draw and are only counted. The numbers follow the live turret state, so the view changes as the server sends new stats.
- It is display only: nothing is sent or changed. **LAYOUT** is the game's own screen, untouched, and drag and drop, controllers and Remove All work there as before (the arc view is look-only, so go back to LAYOUT to change a fit). The switch remembers which view you left open for as long as the client runs.

## Using it

- Open the Turret Layout (the turret panel's layout button), click **ARC RANGE** in the top right of the ship canvas, and **LAYOUT** to go back.

## Settings

- `STAR_EMPIRE_NO_TURRET_ARCS=1` turns it off.

## Needs

Nothing else.

## Under the hood

- Patches the game's `Client.py` (3 hunks, all added lines: the import, one line that filters the frame's events, and the install call at the end of the file).
- Code: `turret_arcs.py` (the switch, the view, the clicks) and `turret_arcs_model.py` (the geometry: mounts from the server's hardpoints, wedge outlines at real scale, rings, which mounts reach a point; pure, no pygame).
- A function runs after the game's `RenderMixin._draw_turret_layout`, found by name, so there is no anchor in the game's drawing code. It works out where the game's canvas and sidebar are the way the game does (it keeps neither), paints over both while ARC RANGE is up, and empties the game's own hit lists for that frame so nothing under the view can be clicked or dropped on. The presses on the switch and the view's controls are taken from the frame's events before the game sees them, and act when the mouse is released on what it went down on.
- The arcs are drawn on one cached layer (each on its own scratch layer first, so they blend), rebuilt only when the zoom, the shown turrets, the lit one or the turrets themselves change.
- Every hook is total: an error switches the view off for the session (logged once) and the game's layout carries on.
