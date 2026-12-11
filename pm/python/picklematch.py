import random
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


LEVELS = ["Beginner", "Novice", "Intermediate", "Advanced"]
STARTING_RATINGS = [1000.0, 1100.0, 1200.0, 1400.0]


@dataclass
class Player:
    id: int | None
    name: str
    skill_level: str = "Beginner"
    rating: float = 1000.0
    games: int = 0
    wins: int = 0
    losses: int = 0
    queued_at: int | None = None

    @property
    def win_pct(self) -> float:
        return 0.0 if self.games == 0 else self.wins / self.games * 100


@dataclass
class Pairing:
    team1: list[Player]
    team2: list[Player]

    @property
    def all(self) -> list[Player]:
        return [*self.team1, *self.team2]


@dataclass
class CourtMatch:
    court_number: int
    pairing: Pairing
    doubles: bool
    target: int


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._initialize()

    def _initialize(self) -> None:
        with self._lock:
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS players(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    skill_level TEXT NOT NULL DEFAULT 'Beginner',
                    rating REAL NOT NULL,
                    games INTEGER NOT NULL,
                    wins INTEGER NOT NULL,
                    losses INTEGER NOT NULL,
                    queued_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS matches(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    played_at TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    target INTEGER NOT NULL,
                    team1 TEXT NOT NULL,
                    team2 TEXT NOT NULL,
                    score1 INTEGER NOT NULL,
                    score2 INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings(
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                """
            )
            columns = {
                row["name"]
                for row in self.connection.execute("PRAGMA table_info(players)")
            }
            if "skill_level" not in columns:
                self.connection.execute(
                    "ALTER TABLE players ADD COLUMN skill_level TEXT NOT NULL DEFAULT 'Beginner'"
                )
                self.connection.execute(
                    """
                    UPDATE players SET skill_level =
                    CASE WHEN rating < 1100 THEN 'Beginner'
                         WHEN rating < 1200 THEN 'Novice'
                         WHEN rating < 1400 THEN 'Intermediate'
                         ELSE 'Advanced' END
                    """
                )
            self.connection.commit()

    def players(self) -> list[Player]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT * FROM players ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [self._player(row) for row in rows]

    @staticmethod
    def _player(row: sqlite3.Row) -> Player:
        return Player(
            id=row["id"],
            name=row["name"],
            skill_level=row["skill_level"] if row["skill_level"] in LEVELS else "Beginner",
            rating=float(row["rating"]),
            games=row["games"],
            wins=row["wins"],
            losses=row["losses"],
            queued_at=row["queued_at"],
        )

    def save_player(self, player: Player) -> int:
        values = (
            player.name,
            player.skill_level,
            player.rating,
            player.games,
            player.wins,
            player.losses,
            player.queued_at,
        )
        with self._lock:
            if player.id is None:
                cursor = self.connection.execute(
                    """
                    INSERT INTO players(name, skill_level, rating, games, wins, losses, queued_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                player.id = cursor.lastrowid
            else:
                self.connection.execute(
                    """
                    UPDATE players SET name=?, skill_level=?, rating=?, games=?,
                    wins=?, losses=?, queued_at=? WHERE id=?
                    """,
                    (*values, player.id),
                )
            self.connection.commit()
        return player.id

    def delete_player(self, player_id: int) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM players WHERE id=?", (player_id,))
            self.connection.commit()

    def set_queued(self, player_id: int, queued_at: int | None) -> None:
        with self._lock:
            self.connection.execute(
                "UPDATE players SET queued_at=? WHERE id=?", (queued_at, player_id)
            )
            self.connection.commit()

    def add_match(
        self, mode: str, target: int, team1: str, team2: str, score1: int, score2: int
    ) -> None:
        with self._lock:
            self.connection.execute(
                """
                INSERT INTO matches(played_at, mode, target, team1, team2, score1, score2)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(),
                    mode,
                    target,
                    team1,
                    team2,
                    score1,
                    score2,
                ),
            )
            self.connection.commit()

    def matches(self) -> list[sqlite3.Row]:
        with self._lock:
            return self.connection.execute(
                "SELECT * FROM matches ORDER BY id DESC LIMIT 100"
            ).fetchall()

    def get_setting(self, key: str, default: str) -> str:
        with self._lock:
            row = self.connection.execute(
                "SELECT value FROM settings WHERE key=?", (key,)
            ).fetchone()
        return default if row is None else row["value"]

    def put_setting(self, key: str, value: str) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                (key, value),
            )
            self.connection.commit()

    def reset(self) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM players")
            self.connection.execute("DELETE FROM matches")
            self.connection.commit()


class Game:
    def __init__(self, doubles: bool, target: int, serving: int):
        self.doubles = doubles
        self.target = target
        self.points = [0, 0]
        self.serving = serving
        self.server = 2 if doubles else 1
        self.history: list[tuple[int, int, int, int]] = []

    def _snapshot(self) -> None:
        self.history.append(
            (self.points[0], self.points[1], self.serving, self.server)
        )

    def undo(self) -> None:
        if not self.history:
            return
        points0, points1, serving, server = self.history.pop()
        self.points = [points0, points1]
        self.serving = serving
        self.server = server

    def serve_point(self) -> None:
        self._snapshot()
        self.points[self.serving] += 1

    def fault_or_side_out(self) -> None:
        self._snapshot()
        if self.doubles and self.server == 1:
            self.server = 2
        else:
            self.serving = 1 - self.serving
            self.server = 1

    @property
    def over(self) -> bool:
        return (
            (self.points[0] >= self.target or self.points[1] >= self.target)
            and abs(self.points[0] - self.points[1]) >= 2
        )

    @property
    def winner(self) -> int:
        return 0 if self.points[0] > self.points[1] else 1

    @property
    def call(self) -> str:
        if self.doubles:
            return f"{self.points[self.serving]}-{self.points[1 - self.serving]}-{self.server}"
        return f"{self.points[self.serving]}-{self.points[1 - self.serving]}"

    @property
    def side(self) -> str:
        return "right (even)" if self.points[self.serving] % 2 == 0 else "left (odd)"


class PickleMatchApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PickleMatch")
        self.geometry("1100x700")
        self.db = Database(Path(__file__).resolve().parent / "picklematch.db")
        self.players: list[Player] = []
        self.matches: list[CourtMatch] = []
        self.active_matches: list[CourtMatch] = []
        self.doubles = True
        self.target = 11
        self.court_count = 1
        self.skill_matching = False
        self.requeue = self.db.get_setting("requeue", "1") == "1"
        self.min_games = int(self.db.get_setting("minGames", "5"))
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.play_frame = ttk.Frame(self.notebook)
        self.players_frame = ttk.Frame(self.notebook)
        self.ranking_frame = ttk.Frame(self.notebook)
        self.history_frame = ttk.Frame(self.notebook)
        self.settings_frame = ttk.Frame(self.notebook)
        for frame, title in (
            (self.play_frame, "Play"),
            (self.players_frame, "Players"),
            (self.ranking_frame, "Leaderboard"),
            (self.history_frame, "History"),
            (self.settings_frame, "Settings"),
        ):
            self.notebook.add(frame, text=title)
        self.build_play_tab()
        self.build_players_tab()
        self.build_ranking_tab()
        self.build_history_tab()
        self.build_settings_tab()
        self.refresh()

    @property
    def queue(self) -> list[Player]:
        result = [p for p in self.players if p.queued_at is not None]
        return sorted(result, key=lambda p: p.queued_at)

    def refresh(self) -> None:
        self.players = self.db.players()
        self.refresh_players()
        self.refresh_ranking()
        self.refresh_history()
        self.refresh_play()

    def active_court_for(self, player: Player) -> int | None:
        for match in self.active_matches:
            if player in match.pairing.all:
                return match.court_number
        return None

    @staticmethod
    def names(players: list[Player]) -> str:
        return " & ".join(p.name for p in players)

    @staticmethod
    def average(players: list[Player]) -> float:
        return sum(p.rating for p in players) / len(players)

    def pair_players(self, selected: list[Player]) -> Pairing:
        if not self.skill_matching:
            shuffled = selected.copy()
            random.shuffle(shuffled)
            split = len(shuffled) // 2
            return Pairing(shuffled[:split], shuffled[split:])
        if not self.doubles:
            return Pairing([selected[0]], [selected[1]])
        best = None
        smallest_gap = float("inf")
        for i in range(len(selected)):
            for j in range(i + 1, len(selected)):
                team1 = [selected[i], selected[j]]
                team1_ids = {p.id for p in team1}
                team2 = [p for p in selected if p.id not in team1_ids]
                gap = abs(
                    sum(LEVELS.index(p.skill_level) for p in team1)
                    - sum(LEVELS.index(p.skill_level) for p in team2)
                )
                if gap < smallest_gap:
                    smallest_gap = gap
                    best = Pairing(team1, team2)
        return best

    def build_play_tab(self) -> None:
        controls = ttk.LabelFrame(self.play_frame, text="Match setup", padding=12)
        controls.pack(fill="x", padx=12, pady=12)
        ttk.Label(controls, text="Mode").grid(row=0, column=0, sticky="w")
        mode = tk.StringVar(value="Doubles")
        ttk.Radiobutton(
            controls, text="Singles", value="Singles", variable=mode,
            command=lambda: self.set_mode(mode.get())
        ).grid(row=0, column=1)
        ttk.Radiobutton(
            controls, text="Doubles", value="Doubles", variable=mode,
            command=lambda: self.set_mode(mode.get())
        ).grid(row=0, column=2)
        ttk.Label(controls, text="Target").grid(row=0, column=3, padx=(20, 5))
        target = tk.StringVar(value="11")
        target_box = ttk.Combobox(
            controls, textvariable=target, values=("11", "15", "21"), width=6
        )
        target_box.grid(row=0, column=4)
        target_box.bind("<<ComboboxSelected>>", lambda _: self.set_target(target.get()))
        ttk.Label(controls, text="Courts").grid(row=0, column=5, padx=(20, 5))
        court_var = tk.StringVar(value="1")
        court_entry = ttk.Entry(controls, textvariable=court_var, width=6)
        court_entry.grid(row=0, column=6)
        court_entry.bind("<FocusOut>", lambda _: self.set_court_count(court_var.get()))
        skill = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            controls,
            text="Match by skill",
            variable=skill,
            command=lambda: setattr(self, "skill_matching", skill.get()),
        ).grid(row=1, column=0, columnspan=2, pady=(12, 0), sticky="w")
        ttk.Button(
            controls, text="Queue everyone", command=self.queue_everyone
        ).grid(row=1, column=3, pady=(12, 0))
        ttk.Button(
            controls, text="Generate matches", command=self.generate_matches
        ).grid(row=1, column=4, columnspan=3, pady=(12, 0), sticky="e")
        body = ttk.Frame(self.play_frame)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Queue").grid(row=0, column=0, sticky="w")
        ttk.Label(body, text="Matches").grid(row=0, column=1, sticky="w")
        self.queue_list = tk.Listbox(body, height=18)
        self.queue_list.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.queue_list.bind("<Double-Button-1>", lambda _: self.remove_selected_queue())
        self.matches_list = tk.Listbox(body, height=18)
        self.matches_list.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        matches_menu = tk.Menu(self.matches_list, tearoff=False)
        matches_menu.add_command(label="Start match", command=self.start_selected_match)
        matches_menu.add_command(label="Record result", command=self.record_selected_result)
        matches_menu.add_command(label="Finish without score", command=self.finish_selected_without_score)
        matches_menu.add_command(label="Remove match", command=self.remove_selected_match)
        self.matches_menu = matches_menu
        self.matches_list.bind("<Button-3>", self.show_matches_menu)

    def set_mode(self, mode: str) -> None:
        self.doubles = mode == "Doubles"
        self.matches.clear()
        self.refresh_play()

    def set_target(self, value: str) -> None:
        self.target = int(value)
        self.refresh_play()

    def set_court_count(self, value: str) -> None:
        try:
            count = int(value)
            if count < 1:
                raise ValueError
            self.court_count = count
            self.matches.clear()
            self.refresh_play()
        except ValueError:
            messagebox.showerror("Invalid courts", "Enter a whole number above 0.")

    def queue_everyone(self) -> None:
        timestamp = int(time.time() * 1000)
        for player in self.players:
            if self.active_court_for(player) is None:
                player.queued_at = timestamp
                timestamp += 1
                self.db.save_player(player)
        self.refresh()

    def remove_selected_queue(self) -> None:
        selection = self.queue_list.curselection()
        if not selection:
            return
        player = self.queue[selection[0]]
        player.queued_at = None
        self.db.save_player(player)
        self.refresh()

    def generate_matches(self) -> None:
        needed = 4 if self.doubles else 2
        waiting = [
            p for p in self.queue
            if p not in [q for m in [*self.matches, *self.active_matches] for q in m.pairing.all]
        ]
        if len(waiting) < needed:
            messagebox.showinfo(
                "Not enough players",
                f"Need at least {needed} players in the queue for one court.",
            )
            return
        free = max(
            0,
            self.court_count - len(self.matches) - len(self.active_matches),
        )
        count = min(free, len(waiting) // needed)
        used = {
            m.court_number for m in [*self.matches, *self.active_matches]
        }
        next_court = 1
        for i in range(count):
            while next_court in used:
                next_court += 1
            selected = waiting[i * needed:(i + 1) * needed]
            match = CourtMatch(
                next_court,
                self.pair_players(selected),
                self.doubles,
                self.target,
            )
            self.matches.append(match)
            used.add(next_court)
            next_court += 1
        self.refresh_play()

    def show_matches_menu(self, event: tk.Event) -> None:
        if self.matches_list.nearest(event.y) >= 0:
            self.matches_list.selection_clear(0, "end")
            self.matches_list.selection_set(self.matches_list.nearest(event.y))
            self.matches_menu.tk_popup(event.x_root, event.y_root)

    def selected_match_index(self) -> int | None:
        selection = self.matches_list.curselection()
        if not selection:
            return None
        return selection[0]

    def remove_selected_match(self) -> None:
        index = self.selected_match_index()
        if index is not None:
            del_index = index
            if del_index < len(self.matches):
                del self.matches[del_index]
            else:
                del_index -= len(self.matches)
                if del_index < len(self.active_matches):
                    del self.active_matches[del_index]
            self.refresh_play()

    def start_selected_match(self) -> None:
        index = self.selected_match_index()
        if index is None or index >= len(self.matches):
            return
        match = self.matches.pop(index)
        for player in match.pairing.all:
            player.queued_at = None
            self.db.save_player(player)
        self.active_matches.append(match)
        self.refresh()

    def record_selected_result(self) -> None:
        index = self.selected_match_index()
        if index is None:
            return
        match_index = index - len(self.matches)
        if match_index < 0 or match_index >= len(self.active_matches):
            messagebox.showinfo("Match not active", "Start the match before recording a result.")
            return
        match = self.active_matches[match_index]
        dialog = tk.Toplevel(self)
        dialog.title(f"Court {match.court_number} result")
        dialog.transient(self)
        dialog.grab_set()
        winner = tk.StringVar(value="Team 1")
        ttk.Label(dialog, text="Winning team").grid(row=0, column=0, padx=12, pady=12)
        ttk.Combobox(
            dialog,
            textvariable=winner,
            values=(f"Team 1 - {self.names(match.pairing.team1)}",
                    f"Team 2 - {self.names(match.pairing.team2)}"),
            state="readonly",
            width=35,
        ).grid(row=0, column=1, padx=12, pady=12)
        score1 = tk.StringVar()
        score2 = tk.StringVar()
        ttk.Label(dialog, text="Team 1 score").grid(row=1, column=0, padx=12)
        ttk.Entry(dialog, textvariable=score1, width=10).grid(row=1, column=1, sticky="w", padx=12)
        ttk.Label(dialog, text="Team 2 score").grid(row=2, column=0, padx=12)
        ttk.Entry(dialog, textvariable=score2, width=10).grid(row=2, column=1, sticky="w", padx=12)

        def save() -> None:
            try:
                s1 = int(score1.get())
                s2 = int(score2.get())
                if s1 < 0 or s2 < 0 or s1 == s2:
                    raise ValueError
                team1_won = s1 > s2
                winner_is_team1 = winner.get().startswith("Team 1")
                if team1_won != winner_is_team1:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid result", "The winning team must have the higher score.")
                return
            self.finish_match(match, s1, s2)
            del self.active_matches[match_index]
            dialog.destroy()
            self.refresh()

        ttk.Button(dialog, text="Cancel", command=dialog.destroy).grid(row=3, column=0, pady=12)
        ttk.Button(dialog, text="Save", command=save).grid(row=3, column=1, pady=12)

    def finish_selected_without_score(self) -> None:
        index = self.selected_match_index()
        if index is None:
            return
        match_index = index - len(self.matches)
        if match_index < 0 or match_index >= len(self.active_matches):
            return
        match = self.active_matches[match_index]
        if not messagebox.askyesno(
            "Finish without score",
            "This match will not be added to history or player records.",
        ):
            return
        timestamp = int(time.time() * 1000)
        for player in match.pairing.all:
            player.queued_at = timestamp if self.requeue else None
            timestamp += 1
            self.db.save_player(player)
        del self.active_matches[match_index]
        self.refresh()

    def finish_match(self, match: CourtMatch, score1: int, score2: int) -> None:
        team1 = match.pairing.team1
        team2 = match.pairing.team2
        average1 = self.average(team1)
        average2 = self.average(team2)
        expected1 = 1 / (1 + 10 ** ((average2 - average1) / 400))
        team1_won = score1 > score2
        for player in team1:
            k = 32.0 if player.games < 10 else 20.0
            player.rating += k * ((1 if team1_won else 0) - expected1)
            player.games += 1
            if team1_won:
                player.wins += 1
            else:
                player.losses += 1
        for player in team2:
            k = 32.0 if player.games < 10 else 20.0
            player.rating += k * ((0 if team1_won else 1) - (1 - expected1))
            player.games += 1
            if team1_won:
                player.losses += 1
            else:
                player.wins += 1
        order = match.pairing.all.copy()
        random.shuffle(order)
        timestamp = int(time.time() * 1000)
        for player in order:
            if self.requeue:
                player.queued_at = timestamp
                timestamp += 1
            self.db.save_player(player)
        self.db.add_match(
            "Doubles" if match.doubles else "Singles",
            match.target,
            self.names(team1),
            self.names(team2),
            score1,
            score2,
        )

    def refresh_play(self) -> None:
        if not hasattr(self, "queue_list"):
            return
        self.queue_list.delete(0, "end")
        for index, player in enumerate(self.queue, start=1):
            wait = int(time.time() * 1000) - (player.queued_at or 0)
            wait_text = "just joined" if wait < 60_000 else f"waiting {wait // 60_000} min"
            self.queue_list.insert(
                "end",
                f"{index}. {player.name} - {player.skill_level} - {wait_text}",
            )
        self.matches_list.delete(0, "end")
        for match in self.matches:
            self.matches_list.insert(
                "end",
                f"Court {match.court_number}: {self.names(match.pairing.team1)} vs "
                f"{self.names(match.pairing.team2)}",
            )
        for match in self.active_matches:
            self.matches_list.insert(
                "end",
                f"Court {match.court_number} [IN PROGRESS]: "
                f"{self.names(match.pairing.team1)} vs "
                f"{self.names(match.pairing.team2)}",
            )

    def build_players_tab(self) -> None:
        toolbar = ttk.Frame(self.players_frame)
        toolbar.pack(fill="x", padx=12, pady=12)
        ttk.Button(toolbar, text="Add player", command=lambda: self.edit_player()).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side="right")
        columns = ("name", "skill", "record", "rating")
        self.players_table = ttk.Treeview(
            self.players_frame, columns=columns, show="headings", height=20
        )
        headings = ("Name", "Skill", "Record", "Rating")
        for column, heading in zip(columns, headings):
            self.players_table.heading(column, text=heading)
            self.players_table.column(column, width=180)
        self.players_table.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.players_table.bind("<Double-1>", lambda _: self.edit_selected_player())

    def refresh_players(self) -> None:
        if not hasattr(self, "players_table"):
            return
        for item in self.players_table.get_children():
            self.players_table.delete(item)
        for player in self.players:
            self.players_table.insert(
                "",
                "end",
                iid=str(player.id),
                values=(
                    player.name,
                    player.skill_level,
                    f"{player.wins}W {player.losses}L",
                    f"{player.rating:.1f}",
                ),
            )

    def edit_selected_player(self) -> None:
        selection = self.players_table.selection()
        if not selection:
            return
        player_id = int(selection[0])
        player = next(p for p in self.players if p.id == player_id)
        self.edit_player(player)

    def edit_player(self, player: Player | None = None) -> None:
        if player is not None and self.active_court_for(player) is not None:
            messagebox.showwarning(
                "Player active",
                f"{player.name} is playing on a court.",
            )
            return
        dialog = tk.Toplevel(self)
        dialog.title("Edit player" if player else "Add player")
        dialog.transient(self)
        dialog.grab_set()
        name = tk.StringVar(value=player.name if player else "")
        level = tk.StringVar(value=player.skill_level if player else "Beginner")
        ttk.Label(dialog, text="Player name").grid(row=0, column=0, padx=12, pady=12)
        ttk.Entry(dialog, textvariable=name, width=30).grid(row=0, column=1, padx=12, pady=12)
        ttk.Label(dialog, text="Skill level").grid(row=1, column=0, padx=12)
        ttk.Combobox(
            dialog, textvariable=level, values=LEVELS, state="readonly"
        ).grid(row=1, column=1, padx=12)

        def save() -> None:
            clean_name = name.get().strip()
            if not clean_name:
                messagebox.showerror("Name required", "Please enter a name.")
                return
            if any(
                p.name.lower() == clean_name.lower() and p.id != (player.id if player else None)
                for p in self.players
            ):
                messagebox.showerror("Duplicate name", "That name is already used.")
                return
            if player is None:
                rating = STARTING_RATINGS[LEVELS.index(level.get())]
                player_to_save = Player(
                    id=None,
                    name=clean_name,
                    skill_level=level.get(),
                    rating=rating,
                )
            else:
                player.name = clean_name
                player.skill_level = level.get()
                player_to_save = player
            self.db.save_player(player_to_save)
            dialog.destroy()
            self.matches.clear()
            self.refresh()

        if player is not None:
            ttk.Button(
                dialog,
                text="Delete",
                command=lambda: self.delete_player(player, dialog),
            ).grid(row=2, column=0, pady=12)
        ttk.Button(dialog, text="Cancel", command=dialog.destroy).grid(row=2, column=1, pady=12)
        ttk.Button(dialog, text="Save", command=save).grid(row=2, column=2, padx=12, pady=12)

    def delete_player(self, player: Player, dialog: tk.Toplevel) -> None:
        if not messagebox.askyesno(
            "Delete player",
            f"Delete {player.name}? Their skill level and record will be removed.",
        ):
            return
        self.db.delete_player(player.id)
        dialog.destroy()
        self.matches.clear()
        self.refresh()

    def build_ranking_tab(self) -> None:
        min_frame = ttk.Frame(self.ranking_frame)
        min_frame.pack(fill="x", padx=12, pady=12)
        ttk.Label(min_frame, text="Minimum ranked games").pack(side="left")
        self.min_games_var = tk.IntVar(value=self.min_games)
        scale = ttk.Scale(
            min_frame,
            from_=1,
            to=20,
            variable=self.min_games_var,
            command=lambda _: self.change_min_games(),
        )
        scale.pack(side="left", fill="x", expand=True, padx=12)
        columns = ("rank", "name", "rating", "record", "win_pct")
        self.ranking_table = ttk.Treeview(
            self.ranking_frame, columns=columns, show="headings", height=20
        )
        for column, heading in zip(
            columns, ("Rank", "Name", "Rating", "Record", "Win %")
        ):
            self.ranking_table.heading(column, text=heading)
            self.ranking_table.column(column, width=160)
        self.ranking_table.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def change_min_games(self) -> None:
        self.min_games = self.min_games_var.get()
        self.db.put_setting("minGames", str(self.min_games))
        self.refresh_ranking()

    def refresh_ranking(self) -> None:
        if not hasattr(self, "ranking_table"):
            return
        for item in self.ranking_table.get_children():
            self.ranking_table.delete(item)
        ranked = [p for p in self.players if p.games >= self.min_games]
        ranked.sort(
            key=lambda p: (-p.rating, -p.win_pct, -p.games)
        )
        for rank, player in enumerate(ranked, start=1):
            self.ranking_table.insert(
                "",
                "end",
                values=(
                    rank,
                    player.name,
                    f"{player.rating:.1f}",
                    f"{player.wins}W {player.losses}L",
                    f"{player.win_pct:.0f}%",
                ),
            )

    def build_history_tab(self) -> None:
        columns = ("date", "mode", "team1", "score", "team2")
        self.history_table = ttk.Treeview(
            self.history_frame, columns=columns, show="headings", height=20
        )
        for column, heading in zip(
            columns, ("Date", "Mode", "Team 1", "Score", "Team 2")
        ):
            self.history_table.heading(column, text=heading)
            self.history_table.column(column, width=190)
        self.history_table.pack(fill="both", expand=True, padx=12, pady=12)

    def refresh_history(self) -> None:
        if not hasattr(self, "history_table"):
            return
        for item in self.history_table.get_children():
            self.history_table.delete(item)
        for match in self.db.matches():
            try:
                date = datetime.fromisoformat(match["played_at"]).strftime(
                    "%b %d, %I:%M %p"
                )
            except ValueError:
                date = match["played_at"]
            self.history_table.insert(
                "",
                "end",
                values=(
                    date,
                    f'{match["mode"]} to {match["target"]}',
                    match["team1"],
                    f'{match["score1"]} - {match["score2"]}',
                    match["team2"],
                ),
            )

    def build_settings_tab(self) -> None:
        frame = ttk.Frame(self.settings_frame, padding=20)
        frame.pack(fill="both", expand=True)
        requeue = tk.BooleanVar(value=self.requeue)
        ttk.Checkbutton(
            frame,
            text="Re-queue players after a match",
            variable=requeue,
            command=lambda: self.set_requeue(requeue.get()),
        ).pack(anchor="w")
        ttk.Label(
            frame,
            text=(
                "- Games go to 11, 15, or 21 and must be won by 2 points.\n"
                "- Only the serving side can score. Doubles starts at 0-0-2.\n"
                "- Server 1 passes to Server 2 after a fault; Server 2 fault is a side out."
            ),
            justify="left",
        ).pack(anchor="w", pady=20)
        ttk.Button(
            frame, text="Reset all data", command=self.reset_data
        ).pack(anchor="w")

    def set_requeue(self, value: bool) -> None:
        self.requeue = value
        self.db.put_setting("requeue", "1" if value else "0")

    def reset_data(self) -> None:
        if not messagebox.askyesno(
            "Reset all data",
            "All players, skill levels and match history will be deleted.",
        ):
            return
        self.db.reset()
        self.matches.clear()
        self.active_matches.clear()
        self.refresh()


if __name__ == "__main__":
    app = PickleMatchApp()
    app.mainloop()
