# Quest Route Audit in C#

The C# command-line application reads the same JSON model as the original
Python tool. It tests reachable inventory and one-time action states, returns
winning and failing routes, and requires no Unity editor or Python runtime.

## Windows x64 build and use

From the repository root with the .NET 8 SDK:

```powershell
dotnet publish QuestRouteAudit.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o out
.\out\QuestRouteAudit.exe example.json
```

The sample returns exit code 1 intentionally: the player can spend the only
token on a locker instead of the gate. Check `trap_entries` for the action
sequence and `winning_route` for a successful route. Exit codes 0, 1, 2 and 3
mean safe, trapped/unwinnable, invalid input, and inconclusive, respectively.
The search bounds may be set via `--max-states`, `--max-edges` and `--report-limit`.

See [the model guide](README.md) for JSON fields and limitations.

For branching outcomes, see [finite goal guarantees](OUTCOMES.md). The v1.2.0
Windows ZIP requires the .NET 8 x64 Runtime. Extract it and run
`./QuestRouteAudit.exe example-evacuation.json` from PowerShell.
