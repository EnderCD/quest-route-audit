"""Exercise the built C# CLI, plus a slower independent fixed-point oracle."""
import json
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

DOTNET = os.environ.get("DOTNET", "dotnet")
DLL = Path(__file__).parent / "bin/Release/net8.0/QuestRouteAudit.dll"

def run(rooms, *limits, **extra):
    model = dict(start="start", goals=["goal"], items={}, rooms=rooms)
    model.update(extra)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "quest.json"
        path.write_text(json.dumps(model), encoding="utf-8")
        p = subprocess.run([DOTNET, str(DLL), str(path), *limits], capture_output=True, text=True)
        return p.returncode, json.loads(p.stdout) if p.stdout else None

def move(id_, *targets):
    return dict(id=id_, **({"to": targets[0]} if len(targets) == 1 else {
        "outcomes": [{"to": t} for t in targets]
    }))

class OutcomeTests(unittest.TestCase):
    def test_deterministic_backward_compatibility(self):
        code, report = run(dict(start=[move("walk", "goal")], goal=[]))
        self.assertEqual((code, report), (0, dict(status="ok", states=2, edges=1, trapped_states=0,
            trapped_by_room={}, winning_route=[dict(action="walk", room="goal", inventory={})], trap_entries=[])))

    def test_all_outcomes_win_with_bounded_policy(self):
        code, report = run(dict(start=[move("fork", "left", "right")], goal=[],
                                left=[move("finish-a", "goal")], right=[move("finish-b", "goal")]))
        g = report["goal_guarantee"]
        self.assertEqual((code, g["from_start"], g["max_steps"], g["first_action"]), (0, True, 2, "fork"))

    def test_repeatable_lucky_loop_not_guaranteed(self):
        code, report = run(dict(start=[move("roll", "start", "goal")], goal=[]))
        g = report["goal_guarantee"]
        self.assertEqual((code, report["status"], g["from_start"]), (1, "not_guaranteed", False))
        self.assertEqual(g["adverse_first_outcomes"][0]["room"], "start")
        self.assertEqual(report["winning_route"][0]["room"], "goal")

    def test_trap_possible_but_choice_can_prevent_it(self):
        code, report = run(dict(start=[move("gamble", "void", "goal"), move("safe", "goal")],
                                goal=[], void=[]))
        self.assertEqual((code, report["status"], report["goal_guarantee"]["first_action"]), (1, "softlock", "safe"))

    def test_same_successor_does_not_block_counter(self):
        code, report = run(dict(start=[move("either", "goal", "goal")], goal=[]))
        self.assertEqual((code, report["edges"], report["goal_guarantee"]["max_steps"]), (0, 1, 1))

    def test_inconclusive_never_claims_a_guarantee(self):
        code, report = run(dict(start=[move("either", "goal", "extra")], goal=[], extra=[]), "--max-states", "2")
        self.assertEqual((code, report["status"]), (3, "inconclusive"))
        self.assertNotIn("goal_guarantee", report)

    def test_reject_mixed_schema(self):
        self.assertEqual(run(dict(start=[dict(id="bad", to="goal", outcomes=[{"to":"goal"}]*2)], goal=[]))[0], 2)

    def test_overflow_outcome_disables_entire_action(self):
        m = move("roll", "goal", "goal")
        m["outcomes"][1]["gain"] = {"seed": 1}
        code, report = run(dict(start=[m], goal=[]), items={"seed":1}, initial={"seed":1})
        self.assertEqual((code, report["edges"], report["goal_guarantee"]["from_start"]), (1, 0, False))

    def test_seeded_oracle(self):
        rand = random.Random(2026)
        names = ["start", "goal", "a", "b", "c"]
        for n in range(30):
            outcomes = {x: [rand.choices(names,k=2) for _ in range(rand.randrange(1,4))]
                        if x != "goal" else [] for x in names}
            dist = {"goal": 0}
            for t in range(1, len(names)+1):
                new = {x for x in names if x not in dist and any(all(y in dist for y in a) for a in outcomes[x])}
                if not new: break
                dist.update(dict.fromkeys(new, t))
            rooms = {k: [move(f"{k}-{i}", *a) for i,a in enumerate(actions)] for k,actions in outcomes.items()}
            _, report = run(rooms)
            with self.subTest(n=n):
                self.assertEqual(report["goal_guarantee"]["max_steps"], dist.get("start"))

if __name__ == "__main__":
    unittest.main()
