import copy
import json
import random
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import quest_route_audit as app

BASE = Path(__file__).resolve().parent


class QuestTests(unittest.TestCase):
    def setup_graph(self):
        return json.loads((BASE / "example.json").read_text())

    def audit(self, doc, states=100, edges=100):
        return app.analyze(app.model(doc), states, edges, 5)

    def test_optional_spend_strands_player(self):
        result = self.audit(self.setup_graph())
        self.assertEqual(result["status"], "softlock")
        self.assertEqual(result["trapped_by_room"], {"concourse": 1})
        route = result["trap_entries"][0]["route"]
        self.assertEqual([s["action"] for s in route], ["pick-up-token", "enter-concourse", "open-luggage-locker"])
        self.assertEqual(route[-1]["inventory"], {"token": 0})

    def test_winning_route_is_real(self):
        report = self.audit(self.setup_graph())
        self.assertEqual(report["winning_route"][-1]["action"], "open-platform-gate")

    def test_non_consuming_lock_is_safe(self):
        doc = self.setup_graph()
        doc["rooms"]["concourse"][0]["requires"] = doc["rooms"]["concourse"][0].pop("spend")
        self.assertEqual(self.audit(doc)["status"], "ok")

    def test_one_way_cycle_without_escape(self):
        doc = self.setup_graph()
        doc["rooms"]["concourse"].append({"id": "enter-yard", "to": "yard"})
        doc["rooms"]["yard"] = [{"id": "loop", "to": "yard"}]
        self.assertEqual(self.audit(doc)["trapped_by_room"]["yard"], 2)

    def test_unreachable_room_not_reported(self):
        doc = self.setup_graph()
        doc["rooms"]["unconnected"] = []
        self.assertNotIn("unconnected", self.audit(doc)["trapped_by_room"])

    def test_unwinnable_by_missing_pickup(self):
        doc = self.setup_graph()
        del doc["rooms"]["depot"][0]
        result = self.audit(doc)
        self.assertEqual(result["status"], "unwinnable")
        self.assertIsNone(result["winning_route"])

    def test_cycles_with_exit_do_not_trap(self):
        doc = self.setup_graph()
        doc["rooms"]["concourse"].pop(0)
        doc["rooms"]["concourse"].append({"id": "wait", "to": "concourse"})
        self.assertEqual(self.audit(doc)["status"], "ok")

    def test_real_recovery_route_turns_trap_into_safe_choice(self):
        doc = self.setup_graph()
        doc["rooms"]["concourse"].append({"id": "return-depot", "to": "depot"})
        doc["rooms"]["depot"].append({"id": "trade", "to": "depot", "gain": {"token": 1}})
        self.assertEqual(self.audit(doc)["status"], "ok")

    def test_one_time_flags_are_part_of_state(self):
        doc = self.setup_graph()
        doc["rooms"]["concourse"].append({"id":"refund", "to":"concourse", "gain":{"token":1}, "once":True})
        result = self.audit(doc)
        self.assertEqual(result["status"], "ok")
        self.assertGreater(result["states"], self.audit(self.setup_graph())["states"])

    def test_capacity_prevents_phantom_restock(self):
        graph = app.model(self.setup_graph())
        token = dict(app.transitions(graph, graph.start))["pick-up-token"]
        self.assertNotIn("pick-up-token", dict(app.transitions(graph, token)))

    def test_goals_terminal(self):
        doc = self.setup_graph()
        doc["rooms"]["platform"] = [{"id": "walk-off", "to": "stranded"}]
        doc["rooms"]["stranded"] = []
        self.assertNotIn("stranded", self.audit(doc)["trapped_by_room"])

    def test_limits_never_report_clean(self):
        self.assertEqual(self.audit(self.setup_graph(), states=1)["status"], "inconclusive")
        self.assertEqual(self.audit(self.setup_graph(), edges=1)["status"], "inconclusive")

    def test_rejects_malformed_counts_and_moves(self):
        for invalid in (True, -1, 2, 0.5):
            doc = self.setup_graph()
            doc["initial"] = {"token":invalid}
            with self.assertRaises(ValueError):
                app.model(doc)
        doc = self.setup_graph()
        doc["rooms"]["concourse"][0]["to"] = "missing"
        with self.assertRaises(ValueError):
            app.model(doc)

    def test_generated_graphs_against_independent_reachability(self):
        rng = random.Random(90210)
        names = ["a", "b", "c", "goal"]
        for run in range(80):
            rooms = {name: [] for name in names}
            for room in names:
                if room == "goal":
                    continue
                for index in range(rng.randint(0, 4)):
                    rooms[room].append({
                        "id": f"{room}-{index}", "to": rng.choice(names),
                        "requires": {"token": rng.randrange(2)},
                        "spend": {"token": rng.randrange(2)},
                        "gain": {"token": rng.randrange(2)}, "once": rng.choice([True, False]),
                    })
            start = ("a", 0, frozenset())
            def walk(origin):
                visited, pending = {origin}, [origin]
                while pending:
                    here, count, spent = pending.pop()
                    if here == "goal":
                        continue
                    for action in rooms[here]:
                        label = action["id"]
                        if label in spent or count < action["requires"]["token"] or count < action["spend"]["token"]:
                            continue
                        remaining = count - action["spend"]["token"] + action["gain"]["token"]
                        if remaining > 1:
                            continue
                        next_spent = spent | {label} if action["once"] else spent
                        edge = (action["to"], remaining, next_spent)
                        if edge not in visited:
                            visited.add(edge)
                            pending.append(edge)
                return visited
            reachable = walk(start)
            expected = sum(not any(state[0] == "goal" for state in walk(origin)) for origin in reachable)
            document = {"start": "a", "goals": ["goal"], "items": {"token": 1}, "rooms": rooms}
            report = self.audit(document, states=1024, edges=4096)
            self.assertEqual((report["states"], report["trapped_states"]), (len(reachable), expected), run)

    def test_robust_cli(self):
        cli = [sys.executable, str(BASE / "quest_route_audit.py")]
        for args, expected in [((), 1), (("--max-states", "1"), 3)]:
            result = subprocess.run(cli + [str(BASE / "example.json"), *args], capture_output=True)
            self.assertEqual(result.returncode, expected)
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "test.json"
            file.write_text('{"start":"x","start":"y"}')
            self.assertEqual(subprocess.run(cli + [str(file)],capture_output=True).returncode, 2)
            fixed = copy.deepcopy(self.setup_graph())
            fixed["rooms"]["concourse"].pop(0)
            file.write_text(json.dumps(fixed))
            self.assertEqual(subprocess.run(cli + [str(file)],capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
