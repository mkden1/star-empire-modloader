"""support_target on a stand-in window: the heal target, the fire target, the keys, Shift+click, the marker, the hook."""
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pygame

import support_target as st
from input_replication import AutofireState


class Win:
    """Just what the mod reads from the game's window."""

    def __init__(self):
        self._lock = threading.Lock()
        self._remote_entities = {
            1: {"username": "Ann", "display_name": "Ann", "x": 400.0, "y": 300.0, "shields": 50.0, "max_shields": 200.0, "radius": 20},
            2: {"username": "Bo", "display_name": "Bo", "x": 0.0, "y": 1000.0, "shields": 200.0, "max_shields": 200.0, "radius": 20},
            3: {"username": "Cy", "display_name": "Cy", "x": 3000.0, "y": 0.0, "shields": 100.0, "max_shields": 200.0, "radius": 20},
            4: {"username": "Stranger", "display_name": "Stranger", "x": 100.0, "y": 100.0, "radius": 20},
        }
        self._username = "Me"
        self._squad_state = {"members": ["Ann", "Bo"]}
        self._coalition_state = {"members": ["Cy"]}
        self._local_x = self._local_y = 0.0
        self._cam_x = self._cam_y = 0.0
        self._zoom = 1.0
        self._weapon_defs = []                  # the real client leaves it empty unless an admin reloaded the weapons
        self._ship_specs_data = None            # filled only while the Specs page is open
        self._inventory = [
            {"slot": "weapon_1", "item_class": "weapon", "display_name": "Guardian Salvo", "stats": {"Kind": "Projectile Cannon"}},
            {"slot": "weapon_0", "item_class": "weapon", "display_name": "Mender Beam",
             "stats": {"Kind": "Transference Beam", "Healing": "2,201", "Cargo Size": "66 u"}},
            {"slot": "engine", "item_class": "engine", "display_name": "Thruster", "stats": {}},
        ]
        self.SLOTS = {"Mender Beam": 0, "Guardian Salvo": 1}
        self._autofire = AutofireState()
        self.me = {"effective_detection": 1.0, "active_weapon_name": "Mender Beam", "active_weapon_slot": 0}
        self._station_overlay = None
        self._galaxy_map_open = False
        self._targeted_npc_id = None
        self._targeted_pid = None
        self._targeted_asteroid_id = None
        self._targeted_sun = False
        self.said = []
        self.click_pid, self.click_assist = None, None
        self.seen = []

    def use(self, name):
        """Switch the active weapon (the name and the slot the game reports move together)."""
        self.me["active_weapon_name"] = name
        self.me["active_weapon_slot"] = self.SLOTS.get(name, 0)

    def _find_my_entity(self):
        return self.me

    def _visible_to_local(self, entity, detection):
        return True

    def chat_log(self, text, colour=None):
        self.said.append(text)

    def _F(self, size, bold=False):
        return pygame.font.Font(None, size + 4)

    def _resolve_target(self):
        self.seen.append(dict(pid=self._targeted_pid, npc=self._targeted_npc_id, sun=self._targeted_sun,
                              widget=getattr(self, "_targeted_widget", "absent")))
        if self._targeted_npc_id is not None:
            return {"kind": "npc", "wx": 5000.0, "wy": 5000.0, "vx": 0, "vy": 0, "relation": "enemy", "radius_w": 30.0,
                    "target_id": self._targeted_npc_id, "npc_target_id": self._targeted_npc_id, "asteroid_target_id": None}
        entity = self._remote_entities.get(self._targeted_pid)
        if entity is None:
            return None
        return {"kind": "ship", "wx": entity["x"], "wy": entity["y"], "vx": 0, "vy": 0, "relation": "neutral",
                "radius_w": entity["radius"], "target_id": self._targeted_pid, "npc_target_id": None,
                "asteroid_target_id": None}

    def _pick_ship_click(self, pos, entities, to_screen):
        self.picked = (pos, to_screen(0.0, 0.0))
        return self.click_pid, None, self.click_assist

    def _get_interpolated_entities(self):
        return list(self._remote_entities.values())


ENEMY = {"kind": "npc", "target_id": "n7", "npc_target_id": "n7", "wx": 9.0, "wy": 9.0}


def key(mod=0):
    return pygame.event.Event(pygame.KEYDOWN, key=pygame.K_h, mod=mod)


def down(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=pos)


def up(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, button=button, pos=pos)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()

    def setUp(self):
        st.reset_for_tests()
        self.win = Win()

    def heal_target(self):
        return st._state(self.win)["pid"]


class KeyTests(Base):
    def test_h_walks_the_allies_nearest_first_then_clears_then_starts_again(self):
        seen = []
        for _ in range(5):
            st.on_key(self.win, key())
            seen.append(self.heal_target())
        self.assertEqual(seen, [1, 2, 3, None, 1])                              # Ann, Bo, Cy; the stranger is never offered
        self.assertIn("Heal target: Ann  (shields 25%)", self.win.said)
        self.assertIn("Heal target cleared.", self.win.said)

    def test_shift_h_picks_the_most_hurt(self):
        st.on_key(self.win, key(pygame.KMOD_SHIFT))
        self.assertEqual(self.heal_target(), 1)                                 # Ann at 25%
        self.win._remote_entities[3]["shields"] = 10.0
        st.on_key(self.win, key(pygame.KMOD_LSHIFT))
        self.assertEqual(self.heal_target(), 3)

    def test_ctrl_h_clears(self):
        st.on_key(self.win, key())
        st.on_key(self.win, key(pygame.KMOD_CTRL))
        self.assertIsNone(self.heal_target())
        self.win.said.clear()
        st.on_key(self.win, key(pygame.KMOD_CTRL))                              # nothing to clear: no chat line
        self.assertEqual(self.win.said, [])

    def test_with_no_ally_in_sight_it_says_so(self):
        self.win._remote_entities = {4: self.win._remote_entities[4]}
        st.on_key(self.win, key())
        self.assertIsNone(self.heal_target())
        self.assertEqual(self.win.said, ["No squad or coalition ship in sight to heal."])

    def test_a_docked_or_unseen_ally_is_not_offered(self):
        self.win._remote_entities[1]["docked"] = True
        self.win._visible_to_local = lambda entity, detection: entity["username"] != "Bo"
        st.on_key(self.win, key())
        self.assertEqual(self.heal_target(), 3)

    def test_the_key_does_nothing_when_the_mod_is_off(self):
        with patch.dict(os.environ, {st.ENV_OFF: "1"}):
            st.on_key(self.win, key())
        self.assertIsNone(self.heal_target())

    def test_an_error_switches_the_mod_off_and_does_not_escape(self):
        self.win._remote_entities = None
        with self.assertLogs(st.logger, "ERROR"):
            st.on_key(self.win, key())
        self.assertFalse(st.enabled())


class FireTargetTests(Base):
    def setUp(self):
        super().setUp()
        st.on_key(self.win, key())                                              # heal target: Ann (pid 1)
        self.win._targeted_npc_id = "n7"                                        # the game's target: an enemy

    def test_the_beam_fires_at_the_heal_target_and_the_games_target_is_untouched(self):
        got = st.fire_target(self.win, ENEMY, self.win.me)
        self.assertEqual((got["kind"], got["target_id"], got["npc_target_id"]), ("ship", 1, None))
        self.assertEqual((self.win._targeted_npc_id, self._pid()), ("n7", None))
        self.assertEqual(self.win.seen[-1]["npc"], None)                        # the game resolved a slate with only the ally

    def _pid(self):
        return self.win._targeted_pid

    def test_another_weapon_keeps_the_games_target(self):
        self.win.use("Guardian Salvo")
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.assertEqual(self.win.seen, [])                                     # not even asked

    def test_without_a_heal_target_nothing_changes(self):
        st.on_key(self.win, key(pygame.KMOD_CTRL))
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.assertIsNone(st.fire_target(self.win, None, self.win.me))

    def test_with_no_target_at_all_the_beam_still_fires_at_the_ally(self):
        self.win._targeted_npc_id = None
        got = st.fire_target(self.win, None, self.win.me)
        self.assertEqual(got["target_id"], 1)

    def test_a_heal_target_that_left_falls_back_and_says_so(self):
        del self.win._remote_entities[1]
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.assertIsNone(self.heal_target())
        self.assertEqual(self.win.said[-1], "Heal target lost: Ann")

    def test_a_docked_heal_target_is_dropped(self):
        self.win._remote_entities[1]["docked"] = True
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.assertIsNone(self.heal_target())

    def test_the_beam_is_found_by_name_while_the_definitions_have_not_arrived(self):
        self.win._weapon_defs, self.win._inventory = [], []
        self.win.me["active_weapon_name"] = "Shield Transference Beam"
        self.assertEqual(st.fire_target(self.win, ENEMY, self.win.me)["target_id"], 1)
        self.win.me["active_weapon_name"] = "Guardian Salvo"
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)

    def test_the_definitions_are_re_read_when_the_list_changes(self):
        self.win._inventory = []
        self.win._weapon_defs = [{"display_name": "Salvo", "is_transference": False}]
        self.win.me["active_weapon_name"] = "Salvo"
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.win._weapon_defs = [{"display_name": "Salvo", "is_transference": True}]
        self.assertEqual(st.fire_target(self.win, ENEMY, self.win.me)["target_id"], 1)

    def test_every_target_slot_is_cleared_for_the_ask_and_put_back_including_ones_a_game_update_adds(self):
        self.win._targeted_sun = True
        self.win._targeted_widget = 5                                           # a slot this mod has never heard of
        st.fire_target(self.win, ENEMY, self.win.me)
        asked = self.win.seen[-1]
        self.assertEqual((asked["pid"], asked["npc"], asked["sun"], asked["widget"]), (1, None, False, None))
        self.assertEqual((self.win._targeted_npc_id, self.win._targeted_sun, self.win._targeted_widget), ("n7", True, 5))

    def test_the_targets_come_back_even_when_the_game_raises(self):
        def boom():
            raise RuntimeError("no")
        self.win._resolve_target = boom
        with self.assertLogs(st.logger, "ERROR"):
            self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)
        self.assertEqual((self.win._targeted_npc_id, self.win._targeted_pid), ("n7", None))
        self.assertFalse(st.enabled())
        self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)      # and now it stays out of the way

    def test_off_by_the_environment_switch(self):
        with patch.dict(os.environ, {st.ENV_OFF: "1"}):
            self.assertIs(st.fire_target(self.win, ENEMY, self.win.me), ENEMY)


class DetectionTests(Base):
    def test_the_fitted_weapons_own_kind_line_decides(self):
        self.assertTrue(st.beam_active(self.win))
        self.win.use("Guardian Salvo")
        self.assertFalse(st.beam_active(self.win))

    def test_the_name_does_not_matter_only_the_kind(self):
        self.win.me["active_weapon_name"] = "Aegis Link"                       # slot 0 still holds the transference beam
        self.assertTrue(st.beam_active(self.win))
        self.win.me["active_weapon_name"] = "Energy Transfer Cannon"
        self.win.me["active_weapon_slot"] = 1                                  # ...and slot 1 a cannon, whatever it is called
        self.assertFalse(st.beam_active(self.win))

    def test_a_swapped_weapon_is_seen_at_once(self):
        self.assertTrue(st.beam_active(self.win))
        self.win._inventory[0]["stats"]["Kind"] = "Transference Beam"          # slot 1's cannon is swapped for a beam
        self.win.use("Guardian Salvo")
        self.win.me["active_weapon_name"] = "Mistletoe Transfer"
        self.assertTrue(st.beam_active(self.win))

    def test_without_an_inventory_row_the_older_signs_still_work(self):
        self.win._inventory = []
        self.win._ship_specs_data = {"weapons": [{"display_name": "Aegis Link", "hps": 1500.0}]}
        self.win.me["active_weapon_name"] = "Aegis Link"
        self.assertTrue(st.beam_active(self.win))
        self.win._ship_specs_data = None
        self.win.me["active_weapon_name"] = "Mistletoe Transfer"
        self.assertTrue(st.beam_active(self.win))

    def test_nothing_is_ever_asked_of_the_server(self):
        self.win._inventory, self.win._ship_specs_data = [], None
        self.win.me["active_weapon_name"] = "Aegis Link"
        self.assertFalse(st.beam_active(self.win))
        self.assertFalse(hasattr(self.win, "_send_fn"))


class AutofireTests(Base):
    def setUp(self):
        super().setUp()
        st.on_key(self.win, key())                                             # H: the nearest ally, Ann, is the heal target
        self.win.said.clear()

    def start(self):
        self.win.said.clear()
        return st.start_autofire(self.win)

    def inputs(self, key=("_targeted_npc_id", "n7"), target="game target"):
        return st.autofire_inputs(self.win, key, target)

    def test_ctrl_space_holds_the_beam_on_the_heal_target_with_no_target_of_the_games(self):
        self.win._targeted_npc_id = None
        self.assertTrue(self.start())
        self.assertEqual(self.win._autofire.target_key, st.AUTOFIRE_KEY)
        self.assertEqual(self.win.said, ["Autofire engaged on heal target Ann for up to 60 seconds."])

    def test_it_is_not_taken_over_without_a_heal_target_or_without_the_beam(self):
        st.on_key(self.win, key(pygame.KMOD_CTRL))
        self.assertFalse(self.start())
        self.assertFalse(self.win._autofire.engaged)
        st.on_key(self.win, key())
        self.win.use("Guardian Salvo")
        self.assertFalse(self.start())
        self.assertFalse(self.win._autofire.engaged)

    def test_a_hold_of_the_games_own_is_left_alone(self):
        self.win._autofire.start(time.monotonic(), ("_targeted_npc_id", "n7"))
        self.assertEqual(self.inputs(), (("_targeted_npc_id", "n7"), "game target"))
        self.assertEqual(self.win._autofire.target_key, ("_targeted_npc_id", "n7"))

    def test_the_game_changing_its_target_does_not_end_the_heal_hold(self):
        self.start()
        for game_key in (("_targeted_npc_id", "n7"), ("_targeted_npc_id", "n9"), None):
            got_key, got_target = self.inputs(game_key, None)
            self.assertEqual(got_key, st.AUTOFIRE_KEY)
            self.assertEqual(got_target["target_id"], 1)                       # the heal target's descriptor
            self.assertEqual(self.win._autofire.refresh(time.monotonic(), got_key, target_available=got_target is not None),
                             (True, None))

    def test_the_shot_goes_to_the_heal_target_with_nothing_else_selected(self):
        self.win._targeted_npc_id = None
        self.start()
        _key, target = self.inputs(None, None)
        self.assertEqual(st.fire_target(self.win, target, self.win.me)["target_id"], 1)

    def test_it_ends_with_the_games_target_lost_when_the_heal_target_goes(self):
        self.start()
        del self.win._remote_entities[1]
        got_key, got_target = self.inputs()
        self.assertIsNone(got_target)
        self.assertEqual(self.win._autofire.refresh(time.monotonic(), got_key, target_available=False), (False, "target_lost"))
        self.assertFalse(self.win._autofire.engaged)

    def test_it_ends_when_the_weapon_is_no_longer_the_beam(self):
        self.start()
        self.win.use("Guardian Salvo")
        got_key, got_target = self.inputs()
        self.assertIsNone(got_target)
        self.assertEqual(self.win._autofire.refresh(time.monotonic(), got_key, target_available=False), (False, "target_lost"))

    def test_it_follows_the_heal_target_when_it_is_changed(self):
        self.start()
        st.on_key(self.win, key())                                             # H: the next ally
        got_key, got_target = self.inputs()
        self.assertEqual((got_key, got_target["target_id"]), (st.AUTOFIRE_KEY, self.heal_target()))

    def test_plain_space_and_the_time_limit_end_it_as_for_any_autofire(self):
        self.start()
        self.assertTrue(self.win._autofire.stop())
        self.start()
        self.assertEqual(self.win._autofire.refresh(time.monotonic() + 61, st.AUTOFIRE_KEY, target_available=True),
                         (False, "expired"))

    def test_the_switch_and_errors_hand_everything_back(self):
        self.start()
        with patch.dict(os.environ, {st.ENV_OFF: "1"}):
            self.assertEqual(self.inputs(), (("_targeted_npc_id", "n7"), "game target"))
            self.assertFalse(st.start_autofire(self.win))
        with patch.object(st, "current", side_effect=RuntimeError("boom")):
            self.assertEqual(self.inputs(), (("_targeted_npc_id", "n7"), "game target"))
        self.assertFalse(st.enabled())                                         # an error switches the mod off for the session


class AnnounceTests(Base):
    def setUp(self):
        super().setUp()
        self.screen = pygame.Surface((1280, 800))
        self.ctx = SimpleNamespace(screen=self.screen, w2s=lambda x, y: (640 + x, 400 + y))
        st.on_key(self.win, key())
        self.win.said.clear()

    def test_it_says_what_the_active_weapon_will_do_once_and_again_when_the_weapon_changes(self):
        st.draw_marker(self.win, self.ctx)
        st.draw_marker(self.win, self.ctx)
        self.assertEqual(self.win.said, ["Heal beam (Mender Beam) fires at Ann; your other weapons fire at your normal target."])
        self.win.use("Guardian Salvo")
        st.draw_marker(self.win, self.ctx)
        st.draw_marker(self.win, self.ctx)
        self.assertEqual(self.win.said[-1], "Active weapon 'Guardian Salvo' is not known as a heal beam: it fires at your normal target.")
        self.assertEqual(len(self.win.said), 2)

    def test_it_says_so_even_when_the_target_is_off_screen(self):
        self.win._remote_entities[1]["x"] = 90000.0
        st.draw_marker(self.win, self.ctx)
        self.assertEqual(len(self.win.said), 1)

    def test_a_new_heal_target_is_announced_again(self):
        st.draw_marker(self.win, self.ctx)
        st.on_key(self.win, key())
        st.draw_marker(self.win, self.ctx)
        self.assertTrue(self.win.said[-1].startswith("Heal beam (Mender Beam) fires at Bo"))

    def test_the_client_log_records_what_was_sent_once_per_weapon_and_target(self):
        self.win._targeted_npc_id = "n7"
        with self.assertLogs(st.logger, "INFO") as logged:
            st.fire_target(self.win, ENEMY, self.win.me)
            st.fire_target(self.win, ENEMY, self.win.me)
        self.assertEqual(len(logged.records), 1)
        self.assertIn("target_id 1", logged.output[0])
        self.assertIn("Mender Beam", logged.output[0])


class ClickTests(Base):
    def setUp(self):
        super().setUp()
        self.surface = pygame.Surface((1280, 800))
        self.shift = patch("pygame.key.get_mods", return_value=pygame.KMOD_SHIFT)
        self.display = patch("pygame.display.get_surface", return_value=self.surface)
        self.shift.start(), self.display.start()
        self.addCleanup(self.shift.stop), self.addCleanup(self.display.stop)

    def test_shift_click_on_a_ship_sets_the_heal_target_and_the_game_never_sees_the_press_or_the_release(self):
        self.win.click_pid = 2
        other = pygame.event.Event(pygame.MOUSEMOTION, pos=(1, 1), rel=(0, 0), buttons=(0, 0, 0))
        kept = st.filter_events(self.win, [down((600, 400)), other, up((600, 400))])
        self.assertEqual(kept, [other])
        self.assertEqual(self.heal_target(), 2)
        self.assertEqual(self.win.said[-1], "Heal target: Bo  (shields 100%)")
        self.assertEqual(self.win.picked[1], (640.0, 400.0))                    # the game's own world-to-screen for the click

    def test_shift_click_on_the_heal_target_clears_it(self):
        self.win.click_pid = 2
        st.filter_events(self.win, [down((1, 1)), up((1, 1))])
        st.filter_events(self.win, [down((1, 1)), up((1, 1))])
        self.assertIsNone(self.heal_target())

    def test_shift_click_moves_the_heal_target_to_another_ship(self):
        self.win.click_pid = 2
        st.filter_events(self.win, [down((1, 1)), up((1, 1))])
        self.win.click_pid = 3
        st.filter_events(self.win, [down((1, 1)), up((1, 1))])
        self.assertEqual(self.heal_target(), 3)

    def test_the_near_miss_bubble_counts(self):
        self.win.click_assist = ("_targeted_pid", 1)
        st.filter_events(self.win, [down((1, 1)), up((1, 1))])
        self.assertEqual(self.heal_target(), 1)
        self.win.click_assist = ("_targeted_npc_id", "n7")                      # an NPC is not a heal target
        self.assertEqual(len(st.filter_events(self.win, [down((1, 1))])), 1)

    def test_a_shift_click_on_empty_space_goes_to_the_game(self):
        events = [down((5, 5)), up((5, 5))]
        self.assertEqual(st.filter_events(self.win, events), events)
        self.assertIsNone(self.heal_target())

    def test_a_click_without_shift_goes_to_the_game(self):
        self.shift.stop()
        self.win.click_pid = 2
        with patch("pygame.key.get_mods", return_value=0):
            events = [down((5, 5)), up((5, 5))]
            self.assertEqual(st.filter_events(self.win, events), events)
        self.assertIsNone(self.heal_target())

    def test_other_buttons_and_the_release_of_a_game_click_pass(self):
        self.win.click_pid = 2
        events = [down((5, 5), button=3), up((5, 5), button=3), up((5, 5))]
        self.assertEqual(st.filter_events(self.win, events), events)

    def test_not_over_a_panel_a_station_screen_or_the_map(self):
        self.win.click_pid = 2
        events = [down((5, 5))]
        self.win._gui_windows = SimpleNamespace(route_pointer=lambda pos: SimpleNamespace(blocked=True))
        self.assertEqual(st.filter_events(self.win, events), events)
        self.win._gui_windows = SimpleNamespace(route_pointer=lambda pos: SimpleNamespace(blocked=False))
        self.win._galaxy_map_open = True
        self.assertEqual(st.filter_events(self.win, events), events)
        self.win._galaxy_map_open = False
        self.win._station_overlay = object()
        self.assertEqual(st.filter_events(self.win, events), events)
        self.assertIsNone(self.heal_target())

    def test_an_error_gives_the_events_back_and_switches_off(self):
        def boom(*args):
            raise RuntimeError("no")
        self.win._pick_ship_click = boom
        events = [down((5, 5))]
        with self.assertLogs(st.logger, "ERROR"):
            self.assertEqual(st.filter_events(self.win, events), events)
        self.assertFalse(st.enabled())


class MarkerTests(Base):
    PER = 1.0

    def setUp(self):
        super().setUp()
        self.screen = pygame.Surface((1280, 800))
        self.screen.fill((3, 5, 9))
        self.ctx = SimpleNamespace(screen=self.screen, w2s=lambda x, y: (640 + x * self.PER, 400 + y * self.PER))
        st.on_key(self.win, key())                                              # heal target: Ann, at (400, 300), radius 20

    def painted(self, x, y, colour):
        return any(tuple(self.screen.get_at((round(x) + dx, round(y) + dy)))[:3] == tuple(colour)
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    def test_a_ring_on_the_heal_target_in_the_beam_colour_while_the_beam_is_active(self):
        box = st.draw_marker(self.win, self.ctx)
        self.assertIsNotNone(box)
        self.assertTrue(self.painted(640 + 400 + 38, 400 + 300, st.RING_ACTIVE))             # radius 20 * 1.5 + 8
        self.assertFalse(self.painted(640 + 400 + 38, 400 + 300, st.RING))

    def test_a_dimmer_ring_and_no_line_while_another_weapon_is_active(self):
        self.win.use("Guardian Salvo")
        st.draw_marker(self.win, self.ctx)
        self.assertTrue(self.painted(640 + 400 + 38, 400 + 300, st.RING))
        self.assertFalse(any(self.painted(640 + 400 * t, 400 + 300 * t, st.RING) for t in (0.2, 0.4, 0.6)))

    def test_a_dotted_line_from_the_ship_while_the_beam_is_active(self):
        st.draw_marker(self.win, self.ctx)
        points = [(640 + 400 * t / 100, 400 + 300 * t / 100) for t in range(0, 100)]
        hits = sum(1 for x, y in points if any(tuple(self.screen.get_at((round(x), round(y))))[:3] == st.RING_ACTIVE for _ in (0,)))
        self.assertGreater(hits, 8)
        self.assertLess(hits, 70)                                               # dotted, not solid

    def test_the_label_and_a_shield_bar(self):
        box = st.draw_marker(self.win, self.ctx)
        self.assertTrue(box.collidepoint(640 + 400, 400 + 300 - 38 - 12 - 4) or box.bottom <= 400 + 300 - 38)
        self.assertIn(("BEAM > Ann", st.RING_ACTIVE), self.win.__dict__["_support_target"]["labels"])
        bar_y = round(400 + 300 + 38 + 14 + 2)
        self.assertEqual(tuple(self.screen.get_at((640 + 400 - 30, bar_y)))[:3], (240, 80, 70))      # 25% shields: red
        self.assertNotEqual(tuple(self.screen.get_at((640 + 400 + 30, bar_y)))[:3], (240, 80, 70))   # the rest of the bar is empty

    def test_the_label_names_the_target_when_another_weapon_is_active(self):
        self.win.use("Guardian Salvo")
        st.draw_marker(self.win, self.ctx)
        self.assertIn(("HEAL TARGET  Ann", st.RING), self.win.__dict__["_support_target"]["labels"])

    def test_nothing_without_a_heal_target(self):
        st.on_key(self.win, key(pygame.KMOD_CTRL))
        before = pygame.image.tobytes(self.screen, "RGB")
        self.assertIsNone(st.draw_marker(self.win, self.ctx))
        self.assertEqual(pygame.image.tobytes(self.screen, "RGB"), before)

    def test_nothing_when_the_target_is_far_off_screen(self):
        self.win._remote_entities[1]["x"] = 90000.0
        self.assertIsNone(st.draw_marker(self.win, self.ctx))
        self.assertEqual(self.heal_target(), 1)                                 # still the heal target, just not in view

    def test_a_target_that_left_is_dropped_with_a_message(self):
        del self.win._remote_entities[1]
        self.assertIsNone(st.draw_marker(self.win, self.ctx))
        self.assertIsNone(self.heal_target())
        self.assertEqual(self.win.said[-1], "Heal target lost: Ann")

    def test_the_ring_grows_with_the_zoom_and_never_gets_tiny(self):
        self.PER = 0.01
        box = st.draw_marker(self.win, self.ctx)
        self.assertTrue(self.painted(640 + 4 + 18, 400 + 3, st.RING_ACTIVE))             # the 18 px floor
        self.PER = 3.0
        self.screen.fill((3, 5, 9))
        st.draw_marker(self.win, self.ctx)                                      # (400, 300) is far off screen at this zoom


class HookTests(Base):
    def make(self):
        calls = []

        class Window:
            def _draw_turret_aim_overlay(self, ctx):
                calls.append("game")
                return "result"
        return Window, calls

    def test_it_runs_after_the_games_overlay_and_keeps_its_result(self):
        Window, calls = self.make()
        st.install(Window)
        with patch.object(st, "draw_marker", side_effect=lambda win, ctx: calls.append("marker")):
            self.assertEqual(Window()._draw_turret_aim_overlay(object()), "result")
        self.assertEqual(calls, ["game", "marker"])
        self.assertEqual(st.install(Window), [])                                # idempotent
        with patch.object(st, "draw_marker", side_effect=lambda win, ctx: calls.append("marker")):
            Window()._draw_turret_aim_overlay(object())
        self.assertEqual(calls.count("marker"), 2)

    def test_it_chains_with_other_wrappers_on_the_same_method_in_either_order(self):
        for ours_first in (True, False):
            Window, calls = self.make()

            def other(Window=Window, calls=calls):
                original = Window._draw_turret_aim_overlay

                def wrapped(self_, ctx):
                    result = original(self_, ctx)
                    calls.append("other")
                    return result
                wrapped.__wrapped__ = original
                Window._draw_turret_aim_overlay = wrapped
            if ours_first:
                st.install(Window)
                other()
            else:
                other()
                st.install(Window)
            with patch.object(st, "draw_marker", side_effect=lambda win, ctx: calls.append("marker")):
                Window()._draw_turret_aim_overlay(object())
            self.assertEqual(sorted(calls), ["game", "marker", "other"], ours_first)
            self.assertEqual(calls[0], "game", ours_first)

    def test_a_failure_in_the_marker_switches_the_mod_off_and_the_game_carries_on(self):
        Window, calls = self.make()
        st.install(Window)
        with patch.object(st, "draw_marker", side_effect=RuntimeError("boom")):
            with self.assertLogs(st.logger, "ERROR"):
                self.assertEqual(Window()._draw_turret_aim_overlay(object()), "result")
        self.assertFalse(st.enabled())

    def test_the_hook_is_on_the_games_method_and_nothing_else_is_missing(self):
        import modloader
        self.assertEqual(modloader.attachment_problems(st), [])


if __name__ == "__main__":
    unittest.main()
