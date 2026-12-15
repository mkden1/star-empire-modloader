# Support target

A separate heal target for the transference (shield) beam, so a Guardian can heal an ally without giving up the enemy target.

## What it does

- The game has one target. A Guardian's missiles fire at it, and the transference beam needs a friendly ship there, so healing means dropping the enemy and picking it again afterwards. This mod keeps a second target, the **heal target**, next to the game's one.
- While the active weapon is a transference beam (its item reads "Kind: Transference Beam"), firing sends the heal target instead of the game's target. Every other weapon, the turrets and everything else still use the game's target, which this mod never changes. Missiles fired from the quick action bar go to the game's target as before, so the beam can be held on the ally while the missiles follow the enemy.
- **Ctrl+Space** (the game's timed autofire) with a heal target set and the beam active holds the beam on the heal target. It needs no target of the game's and carries on when you change that one. It ends when the heal target leaves or docks, when the active weapon is no longer the beam, on a plain **Space**, or after the game's time limit. Without a heal target, Ctrl+Space is the game's own autofire.
- The heal target is marked in the world with a ring, its name and a shield bar. While the beam is the active weapon the marker brightens, reads "BEAM >" and a dotted line runs from your ship to it.
- Without a heal target (or when it has left the system or docked) the beam fires at the game's target, exactly as before.
- Firing stays yours: **Space**, or the game's own **Ctrl+Space** hold.

## Using it

- **H** cycles the heal target through your squad mates and coalition members in sight, nearest first. Past the last one the heal target is cleared, and the next press starts again at the nearest.
- **Shift+H** picks the most hurt one (lowest shields; the nearest on a tie).
- **Ctrl+H** clears it.
- **Shift+click** on a ship sets it; Shift+click on the heal target clears it. Any player ship can be picked this way, not only squad mates.
- A line in the chat log says what the heal target is now (and when it is lost).

## Settings

- `STAR_EMPIRE_NO_SUPPORT_TARGET=1` turns it off.

## Needs

Nothing else.

## Under the hood

- Patches the game's `Client.py` (7 hunks, all added lines): the import, one line that filters the frame's events (the Shift+click), an `H` branch next to Q's in the key chain (so it has the same guards as every other hotkey and the hotkey-shadowing test sees it), one line right after the game has chosen the fire target, two for the autofire (an early exit in the Ctrl+Space branch, and one line giving the game's per-frame autofire check the heal target's key and descriptor while the hold is the heal target's), and the install call at the end of the file.
- Code: `support_target.py` (the state, the keys, the fire target, the marker) and `support_target_model.py` (who counts as an ally, the cycle order, the most hurt, which weapon is the beam; pure, no pygame).
- The heal target's descriptor (position, lead, the ids a fire message carries) is the game's own: `_resolve_target` is asked with a target slate that holds only that ship, and every `_targeted_*` field is put back at once, so the game's real target is never changed.
- The beam is recognised by the "Kind" line of the item fitted in the active weapon slot (the game numbers weapons by their place in the inventory's weapon rows, sorted by slot). Without that row it falls back to a numeric `hps` in the ship specs (the game's own sign of a healing weapon), then to "transfer", "heal", "mend" and similar words in the weapon's name. Nothing is asked of the server.
- The heal-target hold is the game's `AutofireState` started with a key of its own, so its time limit, "target lost" line and Space handling are the game's.
- The marker is drawn by a function that runs after the game's `SolarSystemWindow._draw_turret_aim_overlay`, which is called every frame in flight; `range_rings` and `turret_arcs` wrap the same method and the wrappers chain in either order.
- Every hook is total: an error switches the mod off for the session (logged once) and the game carries on as if it were not there.
