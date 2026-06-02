"""Stage 01 — Fetch a Jira story and return its key fields as structured JSON.

First stage of the QA automation agent pipeline. It wires up the Anthropic SDK
with the local Atlassian MCP server (`mcp-atlassian`, run via `uvx`) attached as
tools, then asks Claude to fetch a single Jira story by key and return its
summary, description, acceptance criteria, and status as validated JSON.

────────────────────────────────────────────────────────────────────────────
SKELETON / NOT RUNNABLE YET
  - Requires real Atlassian credentials in `.env` (see `.env.example`).
  - Requires `uv` on PATH so `uvx mcp-atlassian` can launch the MCP server.
  - The placeholder JIRA_* defaults below let the file import cleanly, but the
    request will fail against Jira until real credentials are supplied.

Runtime dependencies (install once the POC is ready to run):
    pip install "anthropic[mcp]" pydantic     # anthropic[mcp] pulls in `mcp`
    # plus `uv` for the MCP server itself — see project README / .env.example

Why the MCP *tool helpers* and not the `mcp_servers` connector:
  The Claude API's `mcp_servers` parameter connects to *remote* (URL) MCP
  servers. `mcp-atlassian` is a *local stdio* server we spawn with `uvx`, so we
  bridge it with `anthropic.lib.tools.mcp` + the beta tool runner instead.
────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import anthropic
from anthropic.lib.tools.mcp import async_mcp_tool
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters
from pydantic import BaseModel, Field

# Load credentials from `.env` into the environment before reading them below,
# so the script works without manually sourcing `.env` into the shell first.
load_dotenv()

# ── Configuration ────────────────────────────────────────────────────────────
# Credentials are read from the environment (load `.env` into your shell before
# running — see `.env.example`). The placeholder defaults keep this module
# importable without a configured environment; replace them via `.env`, do NOT
# hardcode real secrets here.
JIRA_URL = os.environ.get("JIRA_URL", "https://your-company.atlassian.net")
JIRA_USERNAME = os.environ.get("JIRA_USERNAME", "you@your-company.com")
JIRA_API_TOKEN = os.environ.get("JIRA_API_TOKEN", "your_api_token_here")

# Claude model — the latest, most capable Opus. Adaptive thinking is on so
# Claude can reason about which tool to call and how to shape the result.
MODEL = "claude-opus-4-8"


# ── Output schema ─────────────────────────────────────────────────────────────
# The structured shape we want back. We both (a) hand the JSON Schema to the API
# via `output_config.format` so the final response is guaranteed-valid JSON, and
# (b) re-validate it with Pydantic on our side before returning.
class JiraStory(BaseModel):
    """The key fields this stage extracts from a Jira story."""

    key: str = Field(description="The Jira issue key, e.g. QCOE-4964")
    summary: str = Field(description="The story's title / summary line")
    description: str = Field(description="The full description body, as plain text")
    acceptance_criteria: list[str] = Field(
        default_factory=list,
        description="Acceptance criteria, one entry per criterion (empty if none)",
    )
    status: str = Field(description="Current workflow status, e.g. 'In Progress'")


# JSON Schema handed to the API. `additionalProperties: false` is required for
# structured outputs; every property is listed in `required`.
STORY_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "key": {"type": "string"},
        "summary": {"type": "string"},
        "description": {"type": "string"},
        "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
        "status": {"type": "string"},
    },
    "required": ["key", "summary", "description", "acceptance_criteria", "status"],
    "additionalProperties": False,
}


# ── MCP server wiring ─────────────────────────────────────────────────────────
def _build_server_params() -> StdioServerParameters:
    """Describe how to launch the local Atlassian MCP server.

    We start it the documented way — `uvx mcp-atlassian` — and pass the Jira
    credentials through the child process's environment. We inherit the parent
    environment (so PATH etc. are present for `uvx`) and layer the Jira config
    on top. READ_ONLY_MODE keeps this fetch-only stage from mutating Jira.
    """
    server_env = {
        **os.environ,
        "JIRA_URL": JIRA_URL,
        "JIRA_USERNAME": JIRA_USERNAME,
        "JIRA_API_TOKEN": JIRA_API_TOKEN,
        "READ_ONLY_MODE": "true",
    }
    return StdioServerParameters(
        command="uvx",
        args=["mcp-atlassian"],
        env=server_env,
    )


# ── Prompt ────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are a QA automation assistant. You fetch Jira stories using the "
    "available Atlassian tools and return only the requested fields. When a "
    "field is absent on the issue, return an empty string (or empty list for "
    "acceptance criteria) — never invent content."
)


def _user_message(issue_key: str) -> str:
    return (
        f"Fetch Jira issue {issue_key} and return its summary, description, "
        "acceptance criteria, and current status. Acceptance criteria are often "
        "embedded in the description (e.g. a checklist or an 'Acceptance "
        "Criteria' section) or a dedicated field — extract each criterion as a "
        "separate list item."
    )


# ── Core ──────────────────────────────────────────────────────────────────────
async def fetch_story(issue_key: str) -> JiraStory:
    """Fetch a single Jira story and return it as a validated `JiraStory`.

    Flow: spawn the MCP server over stdio → expose its tools to Claude via the
    beta tool runner → Claude calls e.g. `jira_get_issue`, reads the result, and
    emits the final answer constrained to `STORY_JSON_SCHEMA`.
    """
    # Resolves ANTHROPIC_API_KEY from the environment. Async client because the
    # MCP stdio helpers below are async.
    client = anthropic.AsyncAnthropic()

    async with stdio_client(_build_server_params()) as (read, write):
        async with ClientSession(read, write) as mcp_client:
            await mcp_client.initialize()

            # Discover the Atlassian tools the server exposes and convert each
            # into a tool the runner can call on Claude's behalf.
            tools_result = await mcp_client.list_tools()
            tools = [async_mcp_tool(t, mcp_client) for t in tools_result.tools]

            # The tool runner drives the agentic loop automatically: it calls
            # the API, executes any tool Claude requests against the MCP server,
            # feeds the result back, and repeats until Claude stops. `tool_runner`
            # is synchronous to construct (returns the runner) even on the async
            # client; we iterate it with `async for`.
            runner = client.beta.messages.tool_runner(
                model=MODEL,
                max_tokens=16000,
                thinking={"type": "adaptive"},
                system=SYSTEM_PROMPT,
                tools=tools,
                messages=[{"role": "user", "content": _user_message(issue_key)}],
                # Constrain the *final* turn to our schema so we get clean JSON
                # rather than prose we'd have to parse heuristically.
                output_config={
                    "format": {"type": "json_schema", "schema": STORY_JSON_SCHEMA}
                },
            )

            final_message = None
            async for message in runner:
                final_message = message

    if final_message is None:
        raise RuntimeError("Tool runner produced no messages.")

    # With output_config.format set, the final response's first text block is
    # guaranteed-valid JSON matching STORY_JSON_SCHEMA.
    text = next((b.text for b in final_message.content if b.type == "text"), "")
    data = json.loads(text)
    return JiraStory.model_validate(data)


# ── CLI entry point ─────────────────────────────────────────────────────────
async def _main() -> None:
    # Usage: python stages/01-fetch-story.py QCOE-4964
    # Defaults to the QCOE-4964 test issue; the skill is scoped to the QCOE project.
    issue_key = sys.argv[1] if len(sys.argv) > 1 else "QCOE-4964"

    story = await fetch_story(issue_key)

    # Print the key fields. `model_dump_json` re-serializes the validated model.
    print(story.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
