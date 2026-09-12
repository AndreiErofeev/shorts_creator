# AWS Connection (AI Agent Reference)

Req: `uvx` on PATH (`brew install uv`). MCP server `aws-mcp` (SigV4 proxy; handles auth+routing). Reconnect: `/mcp`.

Tools (`mcp__aws-mcp__aws___*`):
- `run_script`: exec Python in sandbox; `await call_boto3(service_name, operation_name, region_name=None, params=None)`. `operation_name` = boto3 PascalCase (e.g. `GetCallerIdentity`, not `get_caller_identity`). No network except `call_boto3`.
- `list_regions`: all AWS regions.
- `get_regional_availability(resource_type: product|api|cfn, regions[<=10], filters)`: service/API/CFN availability by region. Filter values must exact-match AWS's catalog names (no partial/guessed/pluralized) — call once with no filters to discover valid names first.
- `get_presigned_url`: generate presigned URLs.
- `read_documentation` / `search_documentation`: AWS docs lookup.
- `retrieve_skill`: retrieve an AWS skill.
- `get_tasks(task_ids[<=3], poll_iteration)`: poll long-running calls that returned `status: "working"`. Tasks expire after 5 min; wait `recommended_wait_seconds` between polls.

Verify connection (via `run_script`):
```python
result = await call_boto3(service_name="sts", operation_name="GetCallerIdentity")
result
```
→ `{UserId, Account, Arn}`

Connected identity (as of 2026-09-11):
- Account: `156649446954`
- IAM user: `claude-code`
- ARN: `arn:aws:iam::156649446954:user/claude-code`
