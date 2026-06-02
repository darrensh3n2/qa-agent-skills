# JIRA Skill (QCOE)

Guidance for managing JIRA issues, searches, and workflows through the
**`mcp-atlassian`** MCP server, scoped to the **QCOE** project. Consumed by the
QA automation agent pipeline (see `stages/01-fetch-story.py`).

> **Adapted from** [SpillwaveSolutions/jira](https://github.com/SpillwaveSolutions/jira) (MIT).
> Reviewed for safety (docs-only, no executable code) and modified for this
> project: server changed to `uvx mcp-atlassian`, `JIRA_EMAIL` → `JIRA_USERNAME`,
> stray `mcp__atlassian-evinova__` tool references corrected to `mcp__atlassian__`,
> and a QCOE scope restriction added. Installed by copying the markdown files
> manually — **not** via the upstream `skilz` installer.

## Contents

| File | Purpose |
|------|---------|
| `SKILL.md` | Primary skill — workflows, prerequisites, scope restriction, troubleshooting |
| `references/jql_guide.md` | Comprehensive JQL reference |
| `references/custom_field_discovery.md` | Methodology for discovering custom field IDs |
| `templates/issue_creation.json` | Issue-creation templates and field-format reference |

## Setup

This skill relies on the `atlassian` MCP server configured in `.mcp.json` at the
repo root. Provide credentials via `.env` (see `.env.example`):

- `JIRA_URL`, `JIRA_USERNAME`, `JIRA_API_TOKEN`
- `JIRA_PROJECTS_FILTER=QCOE` — scopes the server to the QCOE project
- `READ_ONLY_MODE=true` — current POC default; blocks all writes

## Scope

⚠️ **All operations are restricted to the `QCOE` project.** Examples in these
files use a placeholder `PROJ` key — use `QCOE` instead. See the *Scope
Restriction* section in `SKILL.md` for the full rule.
