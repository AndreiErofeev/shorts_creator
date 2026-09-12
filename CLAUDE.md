# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Hard Rule for written documents

Compress document as much as possible before saving it without losing any information

## Issues tracker

Use jira to create or update:
- epics to reflect design decitions which require multiple tickets and represent huge piece of the work
- tasks (stories) for implementation work that fits as one feature
    -- story - for big feature
    -- task for a small, quick change
- spike research work that should be done before ticket implementation, do not extract it in a separate ticket small research pieces and keep them as part of story

Issue workflow: To Do → Ready for work → In Progress → In Review → Done

## Status

This project is not yet started — no source code, build, lint, or test tooling exists yet. This file has no commands or architecture to document until that changes.

## Reference docs

- `docs/aws-connection.md` — how to connect to and use AWS via the `aws-mcp` MCP server.
- `docs/jira-connection.md` — how to connect to and use Jira via the `atlassian` MCP server, including project/board IDs

## Deploy & Handoff

After any production deploy: verify the change live (hit the endpoint / check the bot responds), then invoke /handoff skill to write or update `handoff.md` at repo root with what changed, the branch, the deployed commit SHA, and any known follow-ups.