# Finite guarantees under arbitrary outcomes

An action with a deterministic destination still uses `to` and optional `gain`.
An action with multiple possible results uses an `outcomes` array of 2–64 objects.
Each result has a `to` and an optional `gain`; top-level `to` and `gain` are
not allowed on that action. Requirements, spending and one-time use apply to
the whole action. The action is enabled only if the resulting inventory for
every modeled outcome fits its declared caps. Outcomes producing the same full
state are deduplicated; the exploration budget counts candidate outcomes before
deduplication.

Use the sample with the built executable:

    dotnet build -c Release
    dotnet bin/Release/net8.0/QuestRouteAudit.dll example-outcomes.json
    python3 verify_outcomes.py

In the sample, a shuttle can arrive or the player may need to retry. There is a
possible winning route, but there is no finite worst-case guarantee: the shuttle
could keep failing to arrive. There are no probability assumptions. The
`goal_guarantee` object reports whether a strategy exists from the start, one
first action for a strategy with the fewest worst-case steps, its step bound,
the number of winning states and, when not guaranteed, one adverse immediate
outcome for each of the first configured number of enabled actions. These
adverse outcomes are not a complete counterstrategy report. A start already
in a goal has a zero-step guarantee and needs no action.

Guaranteed reachability is the least fixed point seeded at terminal goals:
a state becomes winning when some action's every possible successor is
winning. The older possible-route/softlock report remains useful; a good
strategy may coexist with a bad choice that can softlock. The CLI returns
1 for either a reachable trap or lack of a start guarantee with outcomes.
If exploration limits are hit, exit 3 never claims a guarantee. Models with
deterministic actions only retain the prior output and exit behavior.

This tool does not run a game engine or model stochastic fairness, timing,
or unobserved state. Its claims apply only to the supplied model.

### Walking route versus a lucky shortcut

`example-evacuation.json` has a lift that may get you out in one step,
but can drop you at the service stairs. The shortest *possible* route
uses that lift. The best *guaranteed* policy walks through the airlock
in two steps rather than accepting the lift's three-step worst case.

The engine explores reachable states before computing guarantees. Defaults
are 100,000 states, 500,000 candidate outcomes, and five reported witnesses.
Keep the report limit small for long routes: each listed witness includes
its path from the start. The analysis does not replace playtesting.
