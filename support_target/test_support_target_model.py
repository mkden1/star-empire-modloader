"""support_target_model: who counts as an ally, the cycle order, the most hurt, which weapon is the beam."""
import unittest

import support_target_model as m


def ship(name, x, y, shields=None, max_shields=None, **extra):
    row = {"username": name, "display_name": name, "x": x, "y": y}
    if shields is not None:
        row["shields"], row["max_shields"] = shields, max_shields
    row.update(extra)
    return row


SQUAD = m.names_of(["Ann", "Bo"])
COALITION = m.names_of(["bo", "Cy", "Dee"])


class NamesTests(unittest.TestCase):
    def test_names_ignore_case_blanks_and_nonsense(self):
        self.assertEqual(m.names_of(["Ann", " ann ", "", None, 5]), {"ann", "5"})
        self.assertEqual(m.names_of(None), frozenset())

    def test_the_display_name_falls_back_to_the_user_name(self):
        self.assertEqual(m.display_name({"display_name": "The Ann", "username": "ann"}), "The Ann")
        self.assertEqual(m.display_name({"username": "ann"}), "ann")
        self.assertEqual(m.display_name({}), "?")


class FractionTests(unittest.TestCase):
    def test_shields_as_a_fraction(self):
        self.assertEqual(m.shield_fraction(ship("a", 0, 0, 50, 200)), 0.25)
        self.assertEqual(m.shield_fraction(ship("a", 0, 0, 500, 200)), 1.0)
        self.assertEqual(m.shield_fraction(ship("a", 0, 0, -5, 200)), 0.0)

    def test_a_ship_that_does_not_say_reads_as_healthy(self):
        self.assertEqual(m.shield_fraction(ship("a", 0, 0)), 1.0)
        self.assertEqual(m.shield_fraction({"max_shields": 0, "shields": 0}), 1.0)
        self.assertEqual(m.shield_fraction({"max_shields": "x", "shields": 3}), 1.0)


class AlliesTests(unittest.TestCase):
    def rows(self, entities, **kw):
        return m.allies(entities, kw.pop("me", "Me"), kw.pop("squad", SQUAD), kw.pop("coalition", COALITION),
                        kw.pop("origin", (0, 0)), **kw)

    def test_squad_mates_and_coalition_members_nearest_first(self):
        entities = [(1, ship("Ann", 3000, 0)), (2, ship("Cy", 400, 300)), (3, ship("Bo", 0, 1000)),
                    (4, ship("Dee", 9000, 9000))]
        self.assertEqual([ally.pid for ally in self.rows(entities)], [2, 3, 1, 4])
        self.assertEqual(self.rows(entities)[0].distance, 500.0)

    def test_strangers_yourself_and_docked_ships_are_left_out(self):
        entities = [(1, ship("Stranger", 10, 0)), (2, ship("Me", 20, 0)), (3, ship("Ann", 30, 0, docked=True)),
                    (4, ship("ann", 40, 0)), (5, {"username": "", "x": 1, "y": 1})]
        self.assertEqual([ally.pid for ally in self.rows(entities, squad=m.names_of(["Ann", "Stranger", "Me"]),
                                                          coalition=frozenset())], [1, 4])
        self.assertEqual([ally.pid for ally in self.rows(entities)], [4])      # "Ann" matches without case

    def test_a_ship_you_cannot_see_is_not_offered(self):
        entities = [(1, ship("Cy", 10, 0)), (2, ship("Dee", 20, 0))]
        self.assertEqual([a.pid for a in self.rows(entities, visible=lambda e: e["username"] != "Cy")], [2])

    def test_a_row_without_a_place_is_skipped(self):
        entities = [(1, {"username": "Cy"}), (2, {"username": "Dee", "x": "x", "y": 0}), (3, ship("Ann", 5, 5))]
        self.assertEqual([a.pid for a in self.rows(entities)], [3])

    def test_ties_keep_a_steady_order(self):
        entities = [(5, ship("Cy", 100, 0)), (2, ship("Ann", 0, 100)), (9, ship("Bo", -100, 0))]
        self.assertEqual([a.name for a in self.rows(entities)], ["Ann", "Bo", "Cy"])


class CycleTests(unittest.TestCase):
    def rows(self, count):
        return [m.Ally(pid, f"s{pid}", float(pid), 1.0) for pid in range(1, count + 1)]

    def test_forward_walks_the_allies_then_clears_then_starts_again(self):
        rows, current, seen = self.rows(3), None, []
        for _ in range(5):
            current = m.cycle(rows, current)
            seen.append(current)
        self.assertEqual(seen, [1, 2, 3, None, 1])

    def test_backward_starts_at_the_farthest(self):
        rows = self.rows(3)
        self.assertEqual(m.cycle(rows, None, -1), 3)
        self.assertEqual(m.cycle(rows, 3, -1), 2)
        self.assertIsNone(m.cycle(rows, 1, -1))

    def test_a_target_that_is_gone_starts_at_the_nearest(self):
        self.assertEqual(m.cycle(self.rows(3), 99), 1)

    def test_nobody_to_cycle_to(self):
        self.assertIsNone(m.cycle([], None))
        self.assertIsNone(m.cycle([], 4))


class MostHurtTests(unittest.TestCase):
    def test_the_lowest_shields_win_and_the_nearer_one_on_a_tie(self):
        rows = [m.Ally(1, "a", 100.0, 0.9), m.Ally(2, "b", 500.0, 0.2), m.Ally(3, "c", 50.0, 0.2)]
        self.assertEqual(m.most_hurt(rows), 3)

    def test_with_everyone_full_it_is_the_nearest(self):
        rows = [m.Ally(1, "a", 100.0, 1.0), m.Ally(2, "b", 50.0, 1.0)]
        self.assertEqual(m.most_hurt(rows), 2)

    def test_nobody(self):
        self.assertIsNone(m.most_hurt([]))


class WeaponTests(unittest.TestCase):
    DEFS = [{"display_name": "Guardian Salvo", "is_transference": False},
            {"display_name": "Mender Beam", "is_transference": True},
            {"display_name": "Mender Beam II", "is_transference": 1}, {"is_transference": True}, "junk", None]

    def test_the_beams_are_the_flagged_definitions(self):
        self.assertEqual(m.support_weapon_names(self.DEFS), {"Mender Beam", "Mender Beam II"})
        self.assertEqual(m.support_weapon_names(None), frozenset())

    ROWS = [{"slot": "weapon_1", "item_class": "weapon", "stats": {"Kind": "Projectile Cannon"}},
            {"slot": "engine", "stats": {"Kind": "Ion Drive"}},
            {"slot": "weapon_0", "item_class": "weapon", "stats": {"Healing": "2,201", "Kind": "Transference Beam"}},
            {"slot": "weapon_2", "stats": {"Range": "9"}}, "junk"]

    def test_the_kind_of_the_item_in_the_active_slot_counts_the_weapons_in_slot_order(self):
        self.assertEqual(m.weapon_kind(self.ROWS, 0), "Transference Beam")
        self.assertEqual(m.weapon_kind(self.ROWS, 1), "Projectile Cannon")
        self.assertIsNone(m.weapon_kind(self.ROWS, 2))                         # a weapon with no Kind line
        self.assertIsNone(m.weapon_kind(self.ROWS, 3))                         # no such slot
        self.assertIsNone(m.weapon_kind(self.ROWS, -1))
        self.assertIsNone(m.weapon_kind(self.ROWS, "x"))
        self.assertIsNone(m.weapon_kind(None, 0))

    def test_only_a_transference_kind_is_a_heal_beam(self):
        self.assertTrue(m.is_support_kind("Transference Beam"))
        self.assertTrue(m.is_support_kind("transference beam"))
        for kind in ("Projectile Cannon", "Beam", "", None):
            self.assertFalse(m.is_support_kind(kind), kind)

    def test_a_numeric_hps_is_what_the_game_calls_a_healing_weapon(self):
        rows = [{"display_name": "Mender", "hps": 2751.25}, {"display_name": "Zero", "hps": 0},
                {"display_name": "Text", "hps": "1"}, {"display_name": "Flag", "hps": True},
                {"display_name": "Gun", "dps": 10.0, "hps": None}]
        self.assertEqual(m.support_weapon_names(rows), {"Mender", "Zero"})

    def test_a_listed_damage_weapon_is_not_a_beam_even_with_a_healing_name(self):
        rows = [{"display_name": "Repair Cannon", "dps": 500.0}, {"display_name": "Mender", "hps": 9.0}]
        names, known = m.support_weapon_names(rows), m.known_weapon_names(rows)
        self.assertFalse(m.is_support_weapon("Repair Cannon", names, known))
        self.assertTrue(m.is_support_weapon("Mender", names, known))

    def test_a_definition_with_a_healing_value_is_a_beam_too(self):
        defs = [{"display_name": "Siphon", "is_transference": False, "transference_healing": 40.0},
                {"display_name": "Gun", "transference_healing": 0}, {"display_name": "Odd", "transference_healing": "x"}]
        self.assertEqual(m.support_weapon_names(defs), {"Siphon"})
        self.assertEqual(m.known_weapon_names(defs), {"Siphon", "Gun", "Odd"})

    def test_the_definitions_are_the_authority_when_they_name_the_weapon(self):
        defs = [{"display_name": "Energy Transfer Cannon", "is_transference": False}]
        self.assertFalse(m.is_support_weapon("Energy Transfer Cannon", m.support_weapon_names(defs),
                                             m.known_weapon_names(defs)))
        self.assertTrue(m.is_support_weapon("Energy Transfer Cannon", frozenset(), frozenset()))   # not in the list: by name

    def test_healing_words_in_a_name_count_when_the_weapon_is_not_in_the_list(self):
        for name in ("Shield Mender", "Healing Beam", "Hull Repair Beam", "Restoration Beam", "Transference Beam",
                     "Mistletoe Transfer", "Mistletoe Transfer +4"):
            self.assertTrue(m.is_support_weapon(name, frozenset(), frozenset()), name)
        for name in ("Guardian Salvo", "King's Thumper", "Wisplight Laser"):
            self.assertFalse(m.is_support_weapon(name, frozenset(), frozenset()), name)

    def test_the_active_weapon_is_a_beam_by_flag_or_by_name(self):
        names = m.support_weapon_names(self.DEFS)
        self.assertTrue(m.is_support_weapon("Mender Beam", names))
        self.assertFalse(m.is_support_weapon("Guardian Salvo", names))
        self.assertTrue(m.is_support_weapon("Shield Transference Beam", frozenset()))      # definitions not here yet
        self.assertFalse(m.is_support_weapon("", names))
        self.assertFalse(m.is_support_weapon(None, names))


if __name__ == "__main__":
    unittest.main()
