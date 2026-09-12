# Jira Connection & Workflow (AI Agent Reference)

MCP server `atlassian` (HTTP, OAuth). Reconnect: `/mcp`. Get `cloudId` once via `getAccessibleAtlassianResources`, reuse on every call. Site cloudId: `d46df2d1-cbbc-46ba-9f77-50d835af29d7`.

Project: key `KAN` ("Shorts Creator AGENTS"). Board: id `2`, "KAN board", team-managed, filter = project KAN → all project issues appear automatically, no board maintenance needed.

Columns/statuses: `To Do` → `Ready for work` → `In Progress` → `In Review` → `Done`. `Ready for work` means queued/refined but not started — it sits between `To Do` and `In Progress`.

Status categories (checked 2026-09-12: `Done` still reports category **In Progress**, so `statusCategory = Done` / `!= Done` are unreliable — filter on `status = Done` / `status != Done` instead; fix via Project settings → Workflow when convenient):
- `To Do`, `Ready for work` → To Do
- `In Progress`, `In Review`, `Done` (misconfigured) → In Progress

Issue types (project KAN): `Epic` (big/research work spanning many issues — create first, link children via `parent`), `Story` (user-facing feature), `Task` (concrete work item), `Subtask` (breakdown of a Task/Story).

Agent workflow:
1. New issue seen → refine: read description, fill gaps (acceptance criteria, links), set correct issue type, set `parent` epic if part of larger research/work.
2. Create → lands in `To Do` by default.
3. Start work → transition to `In Progress`.
4. Work done, awaiting review → transition to `In Review`.
5. Review passed → transition to `Done`.
6. Big/exploratory research spanning multiple issues → create an `Epic` first, then create `Task`/`Story` issues under it (`parent` = epic key).

Wayfinding operations (for the `wayfinder` skill):
- Map = an `Epic` labelled `wayfinder:map`. Current map: `KAN-5`. `KAN-6` is the "Iteration 2" holder epic for deferred spikes, not a map.
- Ticket = a `Task` with `parent` = the map epic and one label `wayfinder:research` | `wayfinder:prototype` | `wayfinder:grilling` | `wayfinder:task`. Body is `## Question`.
- Blocking = native `Blocks` link: `executeWrite(name="createJiraIssueLink", inputs={linkType:"Blocks", inwardIssue:<blocker>, outwardIssue:<blocked>})`.
- Claim = `assignee` set to the dev driving the map (accountId from `atlassianUserInfo`). Open + unassigned = unclaimed.
- Resolve = resolution comment via `addOrEditJiraIssueComment`, then `transitionJiraIssue` to `Done`, then append one line to the map's "Decisions so far".
- Frontier query: `parent = KAN-5 AND status != Done AND assignee IS EMPTY ORDER BY created ASC`, then drop issues with an open "is blocked by" link (read `issuelinks` via `getJiraIssue` view `full`; JQL cannot filter on link status).
- Research findings live at `docs/research/<name>.md` in the working tree (repo has no commits, so no research branches).

Key tools:
- `createJiraIssue(cloudId, projectKey, summary, issueType, parent?, description?, ...)` — create issue/epic
- `editJiraIssue` — update fields/description
- `transitionJiraIssue` — move between statuses
- `searchJiraIssuesUsingJql(cloudId, jql)` — find/triage, e.g. `project = KAN AND status = "To Do"`
- `getJiraIssue` — read one issue by key
- `addOrEditJiraIssueComment` — add/edit comment
- `discover` + `executeRead`/`executeWrite`/`executeDestructive` — anything else (board config, sprints, versions, etc.); never guess an operation name, discover it first
