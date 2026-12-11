import tempfile
import unittest
from pathlib import Path

from picklematch import Database, Game, Pairing, Player


class DatabaseTests(unittest.TestCase):
    def test_player_and_match_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "test.db")
            player = Player(
                id=None, name="Alice", skill_level="Novice", rating=1100
            )
            db.save_player(player)
            db.set_queued(player.id, 123)
            loaded = db.players()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].name, "Alice")
            self.assertEqual(loaded[0].queued_at, 123)
            db.add_match("Doubles", 11, "Alice & Bob", "Cara & Dan", 11, 8)
            self.assertEqual(len(db.matches()), 1)
            db.connection.close()


class GameTests(unittest.TestCase):
    def test_win_requires_two_point_margin(self):
        game = Game(False, 11, 0)
        for _ in range(10):
            game.serve_point()
        game.fault_or_side_out()
        for _ in range(10):
            game.serve_point()
        self.assertFalse(game.over)
        game.serve_point()
        self.assertFalse(game.over)
        game.serve_point()
        self.assertTrue(game.over)

    def test_undo_restores_previous_state(self):
        game = Game(False, 11, 0)
        game.serve_point()
        game.undo()
        self.assertEqual(game.points, [0, 0])

    def test_doubles_second_server_then_side_out(self):
        game = Game(True, 11, 0)
        game.server = 1
        game.fault_or_side_out()
        self.assertEqual(game.server, 2)
        self.assertEqual(game.serving, 0)
        game.fault_or_side_out()
        self.assertEqual(game.server, 1)
        self.assertEqual(game.serving, 1)


class PairingTests(unittest.TestCase):
    def test_pairing_contains_all_players_once(self):
        players = [
            Player(id=i, name=f"P{i}", skill_level="Beginner")
            for i in range(1, 5)
        ]
        pairing = Pairing(players[:2], players[2:])
        self.assertEqual(len(pairing.all), 4)
        self.assertEqual(
            {p.id for p in pairing.all},
            {p.id for p in players},
        )


if __name__ == "__main__":
    unittest.main()
