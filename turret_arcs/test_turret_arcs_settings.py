"""turret_arcs_settings: what is remembered (a colour per turret per ship, the flight tooltip) and how it is read and saved."""
import json
import os
import tempfile
import unittest

import turret_arcs_settings as cfg


class CleanTests(unittest.TestCase):
    def test_nothing_or_rubbish_means_the_defaults(self):
        for raw in (None, [], "x", 3, {}, {"colours": 5}, {"flight_tooltip": "yes"}):
            self.assertEqual(cfg.clean(raw), {"colours": {}, "flight_tooltip": True}, raw)

    def test_good_entries_are_kept_and_bad_ones_dropped(self):
        raw = {"flight_tooltip": False,
               "colours": {"hull": {"4": [255, 0, 0], "5": [300, 0, 0], "six": [1, 2, 3], "7": [1, 2], "8": "red", "-1": [0, 0, 0]},
                           "empty": {"1": "bad"}, 5: {"1": [1, 2, 3]}, "notdict": []}}
        self.assertEqual(cfg.clean(raw), {"flight_tooltip": False, "colours": {"hull": {"4": [255, 0, 0], "-1": [0, 0, 0]}}})


class ColourTests(unittest.TestCase):
    def test_the_palette_gives_each_mount_number_its_own_colour_and_wraps(self):
        state = cfg.defaults()
        first = [cfg.colour_of(state, "hull", index) for index in range(len(cfg.MOUNT_COLOURS))]
        self.assertEqual(len(set(first)), len(cfg.MOUNT_COLOURS))
        self.assertEqual(cfg.colour_of(state, "hull", len(cfg.MOUNT_COLOURS)), first[0])
        self.assertEqual(cfg.colour_of(state, None, 2), cfg.MOUNT_COLOURS[2])

    def test_a_picked_colour_wins_only_on_its_ship_and_mount(self):
        state = cfg.with_colour(cfg.defaults(), "hull", 4, (1, 2, 3))
        self.assertEqual(cfg.colour_of(state, "hull", 4), (1, 2, 3))
        self.assertEqual(cfg.colour_of(state, "hull", 5), cfg.MOUNT_COLOURS[5])
        self.assertEqual(cfg.colour_of(state, "other", 4), cfg.MOUNT_COLOURS[4])

    def test_none_goes_back_to_the_palette_and_tidies_up(self):
        state = cfg.with_colour(cfg.with_colour(cfg.defaults(), "hull", 4, (1, 2, 3)), "hull", 4, None)
        self.assertEqual(state["colours"], {})

    def test_a_bad_colour_changes_nothing(self):
        state = cfg.with_colour(cfg.defaults(), "hull", 4, (1, 2, 999))
        self.assertEqual(state["colours"], {})
        self.assertEqual(cfg.with_colour(cfg.defaults(), "hull", 4, "red")["colours"], {})

    def test_the_picker_offers_the_palette_and_a_few_plain_colours_without_repeats(self):
        self.assertEqual(len(set(cfg.PICKER_COLOURS)), len(cfg.PICKER_COLOURS))
        self.assertTrue(set(cfg.MOUNT_COLOURS) <= set(cfg.PICKER_COLOURS))


class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "sub", "turret_arcs.json")
        cfg.configure_for_tests(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_a_missing_file_means_the_defaults(self):
        self.assertEqual(cfg.load(), cfg.defaults())

    def test_what_is_saved_is_read_back(self):
        cfg.update(cfg.with_colour({**cfg.defaults(), "flight_tooltip": False}, "hull", 3, (9, 8, 7)))
        cfg.settings = cfg.defaults()
        self.assertEqual(cfg.load(), {"flight_tooltip": False, "colours": {"hull": {"3": [9, 8, 7]}}})

    def test_a_broken_file_means_the_defaults_and_a_warning(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with self.assertLogs(cfg.logger, "WARNING"):
            self.assertEqual(cfg.load(), cfg.defaults())

    def test_a_hand_edited_file_is_cleaned(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"colours": {"hull": {"1": [5, 5, 5], "2": "x"}}, "extra": 1}, handle)
        self.assertEqual(cfg.load(), {"colours": {"hull": {"1": [5, 5, 5]}}, "flight_tooltip": True})

    def test_an_unwritable_place_is_logged_and_does_not_raise(self):
        cfg.configure_for_tests(os.path.join(self.folder.name, "file.txt", "turret_arcs.json"))
        with open(os.path.join(self.folder.name, "file.txt"), "w", encoding="utf-8") as handle:
            handle.write("a file where a folder is needed")
        with self.assertLogs(cfg.logger, "ERROR"):
            cfg.update(cfg.defaults())

    def test_outside_the_tests_a_save_runs_on_a_thread(self):
        import threading
        cfg._synchronous = False
        try:
            before = {thread.name for thread in threading.enumerate()}
            cfg.save(wait=True)
            self.assertTrue(os.path.exists(self.path))
            self.assertNotIn("turret_arcs_save", before)
        finally:
            cfg._synchronous = True


if __name__ == "__main__":
    unittest.main()
