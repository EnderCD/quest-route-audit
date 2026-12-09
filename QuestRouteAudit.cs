using System.Globalization;
using System.Text.Json;

return Audit.MainEntry(args);

record State(string Room, string Inventory, ulong Used);
record Outcome(string To, int[] Gain);
record Move(string Id, Outcome[] Outcomes, int[] Need, int[] Cost, ulong Once);
record Transition(string Action, State[] Targets);
record Graph(State Start, string[] Items, int[] Caps, HashSet<string> Goals, Dictionary<string, Move[]> Rooms, bool Branching);

static class Audit
{
    static string Name(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.String || value.GetString() is not { } s ||
            string.IsNullOrWhiteSpace(s) || s.Any(c => c < 32))
            throw new InvalidDataException("Expected a nonempty name without control characters.");
        return s;
    }

    static Dictionary<string, JsonElement> Object(JsonElement e, string scope)
    {
        if (e.ValueKind != JsonValueKind.Object) throw new InvalidDataException($"{scope}: expected object");
        var map = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var p in e.EnumerateObject())
            if (!map.TryAdd(p.Name, p.Value)) throw new InvalidDataException($"{scope}: duplicate key {p.Name}");
        return map;
    }

    static void Fields(Dictionary<string, JsonElement> m, string scope, string[] required, params string[] optional)
    {
        foreach (string k in required)
            if (!m.ContainsKey(k)) throw new InvalidDataException($"{scope}: missing field {k}");
        foreach (string k in m.Keys)
            if (!required.Contains(k) && !optional.Contains(k)) throw new InvalidDataException($"{scope}: unknown field {k}");
    }

    static int Count(JsonElement e, int max)
    {
        if (e.ValueKind != JsonValueKind.Number || !e.TryGetInt32(out int v) || v < 0 || v > max)
            throw new InvalidDataException($"Expected an integer between 0 and {max}.");
        return v;
    }

    static Graph Read(JsonElement root)
    {
        var doc = Object(root, "graph");
        Fields(doc, "graph", ["start", "goals", "items", "rooms"], "initial");
        var declared = Object(doc["items"], "items");
        if (declared.Count > 32) throw new InvalidDataException("Maximum 32 item types.");
        var items = declared.Keys.Order(StringComparer.Ordinal).ToArray();
        if (items.Any(k => string.IsNullOrWhiteSpace(k) || k.Any(c => c < 32)))
            throw new InvalidDataException("Invalid item name.");
        var caps = items.Select(n => Count(declared[n], 1000)).ToArray();
        var indexes = items.Select((n, i) => (n, i)).ToDictionary(x => x.n, x => x.i, StringComparer.Ordinal);
        int[] Vec(Dictionary<string, JsonElement> m, string k)
        {
            var a = new int[items.Length];
            if (!m.TryGetValue(k, out var v)) return a;
            foreach (var (id, quantity) in Object(v, k))
            {
                if (!indexes.TryGetValue(id, out int i)) throw new InvalidDataException($"{k}: unknown item {id}");
                a[i] = Count(quantity, caps[i]);
            }
            return a;
        }

        string start = Name(doc["start"]);
        var rooms = Object(doc["rooms"], "rooms");
        if (doc["goals"].ValueKind != JsonValueKind.Array) throw new InvalidDataException("Expected a goals array.");
        var goals = doc["goals"].EnumerateArray().Select(Name).ToHashSet(StringComparer.Ordinal);
        if (goals.Count == 0 || !rooms.ContainsKey(start) || goals.Any(g => !rooms.ContainsKey(g)))
            throw new InvalidDataException("A start and at least one valid goal room are required.");
        var routes = new Dictionary<string, Move[]>(StringComparer.Ordinal);
        var ids = new HashSet<string>(StringComparer.Ordinal);
        int once = 0;
        bool branching = false;
        foreach (var (room, actions) in rooms)
        {
            if (string.IsNullOrWhiteSpace(room) || room.Any(c => c < 32) || actions.ValueKind != JsonValueKind.Array)
                throw new InvalidDataException($"Invalid room or actions: {room}");
            var moves = new List<Move>();
            foreach (var action in actions.EnumerateArray())
            {
                var map = Object(action, room);
                bool hasOutcomes = map.TryGetValue("outcomes", out var set);
                if (hasOutcomes)
                    Fields(map, room, ["id"], "to", "outcomes", "requires", "spend", "gain", "once");
                else
                    Fields(map, room, ["id", "to"], "requires", "spend", "gain", "once");
                string id = Name(map["id"]);
                string? deterministicTo = hasOutcomes ? null : Name(map["to"]);
                if (!ids.Add(id) || (deterministicTo is not null && !rooms.ContainsKey(deterministicTo)))
                    throw new InvalidDataException($"Duplicate action or unknown destination: {id}");
                Outcome ReadOutcome(Dictionary<string, JsonElement> fields)
                {
                    string to = Name(fields["to"]);
                    if (!rooms.ContainsKey(to)) throw new InvalidDataException($"Unknown destination: {id}");
                    return new(to, Vec(fields, "gain"));
                }
                Outcome[]? outcomes = null;
                if (hasOutcomes)
                {
                    branching = true;
                    if (map.ContainsKey("to") || map.ContainsKey("gain") ||
                        set.ValueKind != JsonValueKind.Array || set.GetArrayLength() is < 2 or > 64)
                        throw new InvalidDataException($"Action {id}: expected 2–64 outcomes without top-level to or gain.");
                    outcomes = set.EnumerateArray().Select(o =>
                    {
                        var fields = Object(o, id);
                        Fields(fields, id, ["to"], "gain");
                        return ReadOutcome(fields);
                    }).ToArray();
                }
                ulong bit = 0;
                if (map.TryGetValue("once", out var value))
                {
                    if (value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) throw new InvalidDataException("once must be boolean.");
                    if (value.GetBoolean())
                    {
                        if (once == 64) throw new InvalidDataException("Maximum 64 one-time actions.");
                        bit = 1UL << once++;
                    }
                }
                int[] requires = Vec(map, "requires"), spend = Vec(map, "spend");
                outcomes ??= [new(deterministicTo!, Vec(map, "gain"))];
                moves.Add(new(id, outcomes, requires, spend, bit));
            }
            routes.Add(room, moves.OrderBy(m => m.Id, StringComparer.Ordinal).ToArray());
        }
        return new Graph(new(start, new string(Vec(doc, "initial").Select(x => (char)x).ToArray()), 0), items, caps, goals, routes, branching);
    }

    static IEnumerable<Transition> Next(Graph graph, State state)
    {
        foreach (var a in graph.Rooms[state.Room])
        {
            if ((state.Used & a.Once) != 0) continue;
            if (Enumerable.Range(0, graph.Items.Length).Any(i => state.Inventory[i] < Math.Max(a.Need[i], a.Cost[i])))
                continue;
            var targets = new List<State>(a.Outcomes.Length);
            foreach (var outcome in a.Outcomes)
            {
                var next = new char[graph.Items.Length];
                bool valid = true;
                for (int i = 0; i < next.Length; i++)
                {
                    int remaining = state.Inventory[i] - a.Cost[i] + outcome.Gain[i];
                    if (remaining > graph.Caps[i]) { valid = false; break; }
                    next[i] = (char)remaining;
                }
                if (!valid) break;
                targets.Add(new(outcome.To, new string(next), state.Used | a.Once));
            }
            // An action is only legal if every declared outcome fits the inventory.
            if (targets.Count == a.Outcomes.Length)
                yield return new(a.Id, targets.Distinct().ToArray());
        }
    }

    static (int, object) Search(Graph graph, int maxStates, int maxActions, int reportLimit)
    {
        var parents = new Dictionary<State, (State Prior, string Action)?> { [graph.Start] = null };
        var reverse = new Dictionary<State, HashSet<State>>();
        var frontier = new Queue<State>();
        var bfsOrder = new List<State> { graph.Start };
        var goals = new List<State>();
        var enabled = new Dictionary<State, Transition[]>();
        long checkedActions = 0;
        int edges = 0;
        frontier.Enqueue(graph.Start);
        (int, object) Inconclusive(string reason) => (3, new { status = "inconclusive", reason, states = parents.Count });
        while (frontier.TryDequeue(out var state))
        {
            if (graph.Goals.Contains(state.Room)) { goals.Add(state); continue; }
            checkedActions += graph.Rooms[state.Room].Sum(a => (long)a.Outcomes.Length);
            if (checkedActions > maxActions) return Inconclusive("max-edges candidate actions reached");
            var transitions = Next(graph, state).ToArray();
            if (graph.Branching) enabled.Add(state, transitions);
            foreach (var (action, targets) in transitions)
            foreach (var target in targets)
            {
                edges++;
                if (!parents.ContainsKey(target))
                {
                    if (parents.Count >= maxStates) return Inconclusive("max-states reached");
                    parents.Add(target, (state, action)); bfsOrder.Add(target); frontier.Enqueue(target);
                }
                if (!reverse.TryGetValue(target, out var sources)) reverse.Add(target, sources = []);
                sources.Add(state);
            }
        }
        var canWin = new HashSet<State>(goals);
        var work = new Queue<State>(goals);
        while (work.TryDequeue(out var winning))
            if (reverse.TryGetValue(winning, out var sources))
                foreach (var source in sources)
                    if (canWin.Add(source)) work.Enqueue(source);

        object Step(string action, State state) => new { action, room = state.Room,
            inventory = graph.Items.Select((k, i) => (k, i)).ToDictionary(x => x.k, x => (int)state.Inventory[x.i]) };
        List<object> Trace(State state)
        {
            var trace = new List<object>();
            while (parents[state] is { } parent)
            {
                trace.Add(Step(parent.Action, state));
                state = parent.Prior;
            }
            trace.Reverse();
            return trace;
        }

        var traps = new SortedDictionary<string, int>(StringComparer.Ordinal);
        var entries = new List<object>();
        foreach (var state in bfsOrder)
        {
            if (!canWin.Contains(state)) { traps[state.Room] = traps.GetValueOrDefault(state.Room) + 1; continue; }
            if (entries.Count >= reportLimit || graph.Goals.Contains(state.Room)) continue;
            foreach (var (action, targets) in Next(graph, state))
            foreach (var target in targets)
            {
                if (entries.Count >= reportLimit) break;
                if (canWin.Contains(target)) continue;
                var route = Trace(state); route.Add(Step(action, target));
                entries.Add(new { route });
                if (entries.Count >= reportLimit) break;
            }
        }
        string status = traps.Count == 0 ? "ok" : goals.Count == 0 ? "unwinnable" : "softlock";
        if (!graph.Branching)
            return (traps.Count == 0 ? 0 : 1, new { status, states = parents.Count, edges,
                trapped_states = parents.Count - canWin.Count, trapped_by_room = traps,
                winning_route = goals.Count > 0 ? Trace(goals[0]) : null, trap_entries = entries });

        // The least fixed point excludes cycles that can avoid the goal forever.
        var actions = new List<(State Source, string Name, int Pending, int MaxDistance)>();
        var consumers = new Dictionary<State, List<int>>();
        foreach (State source in bfsOrder)
        {
            if (!enabled.TryGetValue(source, out var options)) continue;
            foreach (var option in options)
            {
                int index = actions.Count;
                actions.Add((source, option.Action, option.Targets.Length, 0));
                foreach (var target in option.Targets)
                {
                    if (!consumers.TryGetValue(target, out var users)) consumers.Add(target, users = []);
                    users.Add(index);
                }
            }
        }
        var guarantees = goals.ToDictionary(g => g, _ => (Distance: 0, Action: (string?)null));
        var solved = new Queue<State>(goals);
        while (solved.TryDequeue(out var target))
        {
            if (!consumers.TryGetValue(target, out var users)) continue;
            foreach (int index in users)
            {
                var action = actions[index];
                action.Pending--;
                action.MaxDistance = Math.Max(action.MaxDistance, guarantees[target].Distance);
                actions[index] = action;
                if (action.Pending == 0 && guarantees.TryAdd(action.Source, (action.MaxDistance + 1, action.Name)))
                    solved.Enqueue(action.Source);
            }
        }
        bool guaranteed = guarantees.TryGetValue(graph.Start, out var proof);
        var blockers = enabled.GetValueOrDefault(graph.Start, [])
            .SelectMany(a => a.Targets.Where(t => !guarantees.ContainsKey(t)).Take(1).Select(t => Step(a.Action, t)))
            .Take(reportLimit).ToArray();
        if (status == "ok" && !guaranteed) status = "not_guaranteed";
        return (traps.Count == 0 && guaranteed ? 0 : 1, new { status, states = parents.Count, edges,
            trapped_states = parents.Count - canWin.Count, trapped_by_room = traps,
            winning_route = goals.Count > 0 ? Trace(goals[0]) : null, trap_entries = entries,
            goal_guarantee = new { from_start = guaranteed, first_action = guaranteed ? proof.Action : null,
                max_steps = guaranteed ? (int?)proof.Distance : null, guaranteed_states = guarantees.Count,
                adverse_first_outcomes = guaranteed ? [] : blockers } });
    }

    public static int MainEntry(string[] args)
    {
        var limits = new Dictionary<string, int> { ["--max-states"] = 100000, ["--max-edges"] = 500000, ["--report-limit"] = 5 };
        if (args.Length == 1 && args[0] is "--help" or "-h")
        {
            Console.WriteLine("QuestRouteAudit graph.json [--max-states N] [--max-edges N] [--report-limit N]");
            return 0;
        }
        try
        {
            if (args.Length == 0 || args[0].StartsWith('-')) throw new InvalidDataException("Specify a quest JSON file. See --help.");
            for (int i = 1; i < args.Length; i += 2)
            {
                string flag = args[i];
                if (!limits.ContainsKey(flag) || i + 1 >= args.Length ||
                    !int.TryParse(args[i + 1], NumberStyles.None, CultureInfo.InvariantCulture, out int value) || value <= 0)
                    throw new InvalidDataException($"Invalid option or value: {flag}");
                limits[flag] = value;
            }
            using var stream = File.OpenRead(args[0]);
            if (stream.Length > 2_000_000) throw new InvalidDataException("Graph exceeds 2 MB.");
            byte[] bytes = new byte[(int)stream.Length];
            stream.ReadExactly(bytes);
            var data = bytes.AsMemory(bytes.AsSpan().StartsWith(new byte[] { 239, 187, 191 }) ? 3 : 0);
            using var json = JsonDocument.Parse(data);
            var (code, result) = Search(Read(json.RootElement), limits["--max-states"], limits["--max-edges"], limits["--report-limit"]);
            Console.WriteLine(JsonSerializer.Serialize(result, new JsonSerializerOptions { WriteIndented = true }));
            return code;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidDataException)
        {
            Console.Error.WriteLine($"error: {e.Message}");
            return 2;
        }
    }
}
