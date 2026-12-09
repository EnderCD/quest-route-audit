# Quest Route Audit

Find quest softlocks before playtesting. A room-only graph may show a route to the exit even when the player has already spent the item needed to take that route. This tool explores inventory and one-time action history, then reports concrete paths into states from which victory is impossible.

```sh
python quest_route_audit.py example.json
python -m unittest discover -v
```

Python 3.10+, standard library only. Use `py` on Windows if needed. The synthetic example lets you spend the only token on an optional locker or on the mandatory gate. The result contains a valid route and the shortest witness route to the irreversible wrong choice. Remove the optional token cost, rerun, and watch the result change to `ok`.

## C# and Windows

The [C# CLI](CSHARP.md) supports the same deterministic model and can also
[audit actions with multiple possible outcomes](OUTCOMES.md). That audit
distinguishes a possible win from a win you can guarantee. The model and
commands below describe the original deterministic Python CLI.

## Model

- `start`: room ID. `goals`: one or more terminal rooms.
- `items`: item ID to maximum quantity (0–1000); optional `initial` sets starting quantities.
- `rooms`: room ID to a list of actions. Each action has a globally unique `id` and a destination `to`. Use the same room as the destination for interactions without movement.
- An action may specify `requires` (minimum inventory before action), `spend` (removed), `gain` (added), and `once` (globally single-use). Unspecified item counts are zero. Actions that would exceed capacity are disabled, not clamped.
- A goal ends the quest, even if the input lists outgoing actions. Everything else is a deterministic player choice. No random drops, multiplayer timing, or inferred Unity scenes.

The forward breadth-first search visits each reachable state once and records a shortest path. A reverse search from all reachable goals marks every state with at least one winning continuation. The remaining reachable states are trapped, including cycles that can never reach a goal. `trap_entries` lists up to five transitions crossing from a recoverable state to a trap, ordered by shortest approach; it is not a full list of traps. `unwinnable` means no goal can be reached from the start, so there is no recoverable-to-trap boundary to report. Use `trapped_by_room` to inspect coverage.

Exit codes: **0** all reachable states can still win, **1** softlock or no reachable victory, **2** malformed input/usage, **3** inconclusive because a search budget was exceeded. Use `--max-states`, `--max-edges` and `--report-limit` to tune the run. Bound large scenarios: inventory choices and one-time flags can multiply the state space. The result is only as complete as the input model.

MIT licensed.
