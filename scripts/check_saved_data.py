#!/usr/bin/env python3
"""Can the version that is live read what this version saves? (docs/RELEASE_PROCESS.md, tests.yml)

check_saved_data.py                 Compare with the version on the live site, or with `main` if it does not answer
check_saved_data.py --against REF   Compare with another commit

Both versions use the same storage, and players can be moved back at any time. So this version plays every game and
saves its rooms and the site's data. The older code then opens all of it and plays each room on.

Older code often fills in an empty value for something it cannot find, so a lost board would not fail by itself. That
is why the older version plays and saves every game too: a field that it saves and looks for has to be in the new
rooms as well. New fields, and fields that the older code no longer looks for, make no difference.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

LIVE_URL = "https://chillinwithchai.fun/api/health"
ROOT = Path(__file__).resolve().parent.parent
# Every version fills these in from its own code when it starts.
OWN_GAME_FIELDS = {"live", "draft", "history", "slug", "published", "featured", "stage"}
OWN_FIELDS = {"games", "dailyRanking"}


def save(folder: Path, games: Optional[List[str]] = None) -> int:
    """Play every game, or only `games`, with the code of this checkout. Keeps each step of each game as a room of its own."""
    from scripts import validate_gameplay
    from server.room_persistence import RoomSnapshotStore

    rooms = RoomSnapshotStore(folder / "rooms")
    kept: Dict[Any, Dict] = {}

    class Client(validate_gameplay.InProcessArcadeClient):
        def action(self, payload):
            # Test rooms are left out of the statistics, and those have to be readable too.
            answer = super().action({k: v for k, v in payload.items() if k != "testRoom"})
            with self._app.state_lock:
                room = self._app.rooms.get(str(payload.get("code") or answer[1].get("code")))
                if room:
                    kept[(room["gameId"], room["phase"], room.get("round"))] = json.loads(json.dumps(rooms.serialize_room(room)))
            return answer

    with Client() as client:
        store = client._app.store
        store._save_locked = lambda: None  # written once, below: a file for every step takes most of the time
        report = validate_gameplay.run_validation_suite(client.base_url, games, verbose=False, client_override=client)
        if not report.ok:
            raise SystemExit("The games do not pass on this version, so its data was not checked.")
        store.grant_admin_access("admin@example.com", "Admin", "owner@example.com")
        store.create_admin_invite("invited@example.com", "owner@example.com")
        store.set_host_silent_seconds(60)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "arcade.json").write_text(json.dumps(store.data), encoding="utf-8")
    for number, room in enumerate(kept.values()):
        room["code"] = f"R{number:03d}"
        (folder / "rooms").mkdir(exist_ok=True)
        (folder / "rooms" / f"{room['code']}.json").write_text(json.dumps(room), encoding="utf-8")
    return len(kept)


Field = Tuple[str, ...]  # where a value is in a room, such as ("codenames", "board", "[]", "word")


def _name(key: Any) -> str:
    return re.sub(r"^qa-[0-9a-f]+-", "player ", str(key))  # some fields are kept per player, whose id is random


def fields(value: Any, at: Field = ()) -> Iterator[Field]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield (*at, _name(key))
            yield from fields(inner, (*at, _name(key)))
    elif isinstance(value, list):
        for inner in value:
            yield from fields(inner, (*at, "[]"))


class Watched(dict):
    """A part of a room that notes which fields the code looks for and does not find."""

    at: Field = ()
    missed: Set[Field] = set()

    def _look(self, key: Any) -> None:
        if not dict.__contains__(self, key):
            self.missed.add((*self.at, _name(key)))

    def __contains__(self, key):
        self._look(key)
        return super().__contains__(key)

    def __getitem__(self, key):
        self._look(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._look(key)
        return super().get(key, default)

    def setdefault(self, key, default=None):
        self._look(key)
        return super().setdefault(key, default)

    def pop(self, key, *default):
        self._look(key)
        return super().pop(key, *default)


def watch(value: Any, missed: Set[Field], at: Field = ()) -> Any:
    if isinstance(value, dict):
        watched = Watched((key, watch(inner, missed, (*at, _name(key)))) for key, inner in value.items())
        watched.at, watched.missed = at, missed
        return watched
    if isinstance(value, list):
        return [watch(inner, missed, (*at, "[]")) for inner in value]
    return value


def fields_by_game(folder: Path) -> Dict[str, Set[Field]]:
    found: Dict[str, Set[Field]] = {}
    for path in (folder / "rooms").glob("*.json"):
        room = json.loads(path.read_text(encoding="utf-8"))
        found.setdefault(room["gameId"], set()).update(fields(room))
    return found


def read(folder: Path, own: Path) -> List[str]:
    """Open the saved data with the code in the current folder, and say what it cannot read.

    `own` has what that code saves itself.
    """
    saved = json.loads((folder / "arcade.json").read_text(encoding="utf-8"))
    from server import app
    from server.store import _default_games

    problems = []
    app.store._save_locked = lambda: None
    opened = app.store.data
    for key in sorted(set(saved) - OWN_FIELDS):
        if opened.get(key) != saved[key]:
            problems.append(f"The site's data: {key} is lost or changed")
    games = {g["id"]: g for g in opened["games"]}
    for game in saved["games"]:
        for key in sorted(set(game) - OWN_GAME_FIELDS):
            if games.get(game["id"], {}).get(key) != game[key]:
                problems.append(f"The site's data: {key} of {game['id']} is lost or changed")

    known = {g["id"] for g in _default_games()}
    own_fields, new_fields = fields_by_game(own), fields_by_game(folder)
    missed: Dict[str, Set[Field]] = {}
    load_room = app.room_snapshots.load_room
    app.room_snapshots.load_room = lambda *args, **kwargs: watch(load_room(*args, **kwargs), looked_for)
    for path in sorted((folder / "rooms").glob("*.json")):
        before = json.loads(path.read_text(encoding="utf-8"))
        if before["gameId"] not in known:
            continue  # a new game: the older version never had it
        looked_for = missed.setdefault(before["gameId"], set())
        try:
            problem = play_on(app, before)
        except Exception as error:  # whatever the older code does with it is the result
            problem = f"{type(error).__name__}: {error}"
        if problem:
            problems.append(f"A room of {before['gameId']} in {before['phase']}, round {before.get('round')}: {problem}")
    for game, looked in sorted(missed.items()):
        for field in sorted((looked & own_fields.get(game, set())) - new_fields[game]):
            problems.append(f"Rooms of {game}: {'.'.join(field)} is gone, and that version looks for it")
    return problems


def play_on(app: Any, before: Dict) -> str:
    code, host = before["code"], before["hostId"]

    def act(client: str, kind: str) -> Dict:
        status, answer = app.handle_action({"type": kind, "clientId": client, "code": code})
        if status != 200:
            raise ValueError(f"{kind} answers {status} {answer.get('message', '')}")
        return answer

    room = app.get_or_restore_room(code)
    if not room:
        return "it does not open"
    if room["phase"] != before["phase"]:
        return "it opens in another phase"
    if [(p["id"], p["name"], p["score"]) for p in room["players"]] != [(p["id"], p["name"], p["score"]) for p in before["players"]]:
        return "its players or scores changed"
    for player in [host] + [p["id"] for p in before["players"]]:
        act(player, "rejoin")
    if room.get("roundEndsAt"):  # the timer runs out, so the older code scores the answers
        app._expire_room_timer(room, int(time.time() * 1000) + 10 ** 9)
        act(host, "rejoin")
    act(host, "reset_game")
    return ""


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True)


def older_version(ref: str) -> str:
    """The commit to compare with. The tests on GitHub start with the newest commit only, so it may have to be fetched."""
    if not ref:
        try:
            with urllib.request.urlopen(LIVE_URL, timeout=20) as answer:
                ref = str(json.load(answer)["gitSha"])
        except (OSError, ValueError, KeyError):
            print("::warning::The live site did not say its version. Comparing with main instead.")
            ref = "main"
    if ref == "main" or _git("cat-file", "-e", f"{ref}^{{commit}}").returncode:
        fetched = _git("fetch", "--quiet", "--depth=1", "origin", ref)
        if fetched.returncode:
            raise SystemExit(f"Could not get {ref}: {fetched.stderr.decode()}")
        ref = "FETCH_HEAD"
    return _git("rev-parse", f"{ref}^{{commit}}").stdout.decode().strip()


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--against", default="", metavar="REF")
    parser.add_argument("--read", default="", metavar="FOLDER", help=argparse.SUPPRESS)  # these run inside the older version
    parser.add_argument("--own", default="", metavar="FOLDER", help=argparse.SUPPRESS)
    parser.add_argument("--save", default="", metavar="FOLDER", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.save:
        sys.path.insert(0, os.getcwd())
        save(Path(args.save))
        return 0
    if args.read:
        sys.path.insert(0, os.getcwd())
        problems = read(Path(args.read), Path(args.own))
        print("\n".join(problems))
        return 1 if problems else 0

    sys.path.insert(0, str(ROOT))
    older = older_version(args.against)
    with tempfile.TemporaryDirectory(prefix="cwc-data-") as tmp:
        code, data = Path(tmp) / "older", Path(tmp) / "data"
        archive = subprocess.run(["git", "archive", older], cwd=ROOT, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=BytesIO(archive)) as files:
            files.extractall(code)
        own = Path(tmp) / "own"

        def run_older(*options: str) -> subprocess.Popen:
            return subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), *options], cwd=code, text=True,
                env={**os.environ, "ARCADE_DATA_DIR": options[1]}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )

        saving = run_older("--save", str(own))
        count = save(data)
        said = saving.communicate()[0]
        if saving.returncode:
            print(f"Version {older[:7]} could not play its own games, so nothing was compared:\n{said}")
            return 1
        reading = run_older("--read", str(data), "--own", str(own))
        said = reading.communicate()[0]
    if reading.returncode:
        print(f"Version {older[:7]} cannot read what this version saves, so going back would break it:")
        print(said)
        return 1
    print(f"Version {older[:7]} opened the site's data and {count} rooms that this version saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
