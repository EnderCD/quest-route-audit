"""Find reachable non-winning states in a finite quest graph (Python 3.10+)."""
import argparse
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
import json
from pathlib import Path
import sys


@dataclass(frozen=True)
class State:
    room: str
    items: tuple[int, ...]
    spent: int = 0


@dataclass(frozen=True)
class Move:
    name: str
    target: str
    requires: tuple[int, ...]
    spend: tuple[int, ...]
    gain: tuple[int, ...]
    once: int


@dataclass(frozen=True)
class Graph:
    start: State
    goals: frozenset[str]
    items: tuple[str, ...]
    caps: tuple[int, ...]
    exits: dict[str, tuple[Move, ...]]


def object_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def model(raw):
    def fields(value, required, optional=()):
        if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
            raise ValueError(f"expected fields {', '.join(required)} (optional: {', '.join(optional) or 'none'})")
    def name(value):
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError("names must be nonempty strings without control characters")
        return value
    def count(value, limit):
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError(f"expected an integer between 0 and {limit}")
        return value
    fields(raw, ("start", "goals", "items", "rooms"), ("initial",))
    caps = raw["items"]
    rooms = raw["rooms"]
    if not isinstance(caps, dict) or not isinstance(rooms, dict) or not rooms:
        raise ValueError("items and rooms must be objects, with at least one room")
    if len(caps) > 32:
        raise ValueError("no more than 32 item types supported")
    items = tuple(name(key) for key in sorted(caps))
    limits = tuple(count(caps[key], 1000) for key in items)

    def vector(obj):
        if not isinstance(obj, dict) or obj.keys() - caps.keys():
            raise ValueError("inventory must be an object containing only declared items")
        return tuple(count(obj.get(key, 0), cap) for key, cap in zip(items, limits))

    if not isinstance(raw["goals"], list) or not raw["goals"]:
        raise ValueError("goals must be a nonempty array")
    goals = frozenset(name(value) for value in raw["goals"])
    start = name(raw["start"])
    if start not in rooms or not goals <= rooms.keys():
        raise ValueError("unknown start or goal room")
    exits, once_index, actions = {}, 0, set()
    for room, entries in rooms.items():
        name(room)
        if not isinstance(entries, list):
            raise ValueError("room must provide an array of actions")
        moves = []
        for entry in entries:
            fields(entry, ("id", "to"), ("requires", "spend", "gain", "once"))
            label, target = name(entry["id"]), name(entry["to"])
            if label in actions or target not in rooms:
                raise ValueError(f"duplicate action or unknown target: {label!r}")
            actions.add(label)
            if type(entry.get("once", False)) is not bool:
                raise ValueError("once must be a boolean")
            once = 0
            if entry.get("once"):
                if once_index >= 64:
                    raise ValueError("no more than 64 one-time actions supported")
                once = 1 << once_index
                once_index += 1
            moves.append(Move(label, target, *(vector(entry.get(key, {})) for key in ("requires", "spend", "gain")), once))
        exits[room] = tuple(sorted(moves, key=lambda move: move.name))
    return Graph(State(start, vector(raw.get("initial", {}))), goals, items, limits, exits)


def transitions(graph, state):
    for move in graph.exits[state.room]:
        if state.spent & move.once or any(n < max(need, spend) for n, need, spend in zip(state.items, move.requires, move.spend)):
            continue
        amounts = tuple(n - spend + gain for n, spend, gain in zip(state.items, move.spend, move.gain))
        if any(n > cap for n, cap in zip(amounts, graph.caps)):
            continue
        yield move.name, State(move.target, amounts, state.spent | move.once)


def analyze(graph, max_states, max_edges, report_limit):
    parents = {graph.start: None}
    predecessors = defaultdict(set)
    frontier = deque([graph.start])
    edges, work, wins = 0, 0, []
    while frontier:
        current = frontier.popleft()
        if current.room in graph.goals:
            wins.append(current)
            continue
        work += len(graph.exits[current.room])
        if work > max_edges:
            return {"status": "inconclusive", "reason": "max-edges candidate actions reached", "states": len(parents)}
        for action, next_state in transitions(graph, current):
            edges += 1
            if next_state not in parents:
                if len(parents) >= max_states:
                    return {"status": "inconclusive", "reason": "max-states reached", "states": len(parents)}
                parents[next_state] = (current, action)
                frontier.append(next_state)
            predecessors[next_state].add(current)
    can_win = set(wins)
    pending = deque(wins)
    while pending:
        for prior in predecessors[pending.popleft()]:
            if prior not in can_win:
                can_win.add(prior)
                pending.append(prior)

    def route(state):
        steps = []
        while parents[state] is not None:
            prev, action = parents[state]
            steps.append({"action": action, "room": state.room, "inventory": dict(zip(graph.items, state.items))})
            state = prev
        return list(reversed(steps))

    trapped = Counter(state.room for state in parents if state not in can_win)
    witnesses = []
    for prior in parents:
        if len(witnesses) >= report_limit:
            break
        if prior not in can_win:
            continue
        for action, target in transitions(graph, prior):
            if target not in can_win:
                witnesses.append({"route": route(prior) + [{"action": action, "room": target.room, "inventory": dict(zip(graph.items, target.items))}]})
                if len(witnesses) >= report_limit:
                    break
    return {"status": "ok" if not trapped else ("softlock" if wins else "unwinnable"),
            "states": len(parents), "edges": edges, "trapped_states": sum(trapped.values()),
            "trapped_by_room": dict(sorted(trapped.items())),
            "winning_route": route(wins[0]) if wins else None, "trap_entries": witnesses}


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path)
    parser.add_argument("--max-states", type=positive, default=100_000)
    parser.add_argument("--max-edges", type=positive, default=500_000, help="bound candidate actions examined during graph construction")
    parser.add_argument("--report-limit", type=positive, default=5)
    args = parser.parse_args(argv)
    try:
        with args.graph.open("rb") as stream:
            data = stream.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("graph exceeds 2 MB")
        graph = model(json.loads(data.decode("utf-8-sig"), object_pairs_hook=object_keys))
        result = analyze(graph, args.max_states, args.max_edges, args.report_limit)
    except (OSError, ValueError, RecursionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return {"ok": 0, "softlock": 1, "unwinnable": 1, "inconclusive": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
