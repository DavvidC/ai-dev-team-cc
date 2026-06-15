# ai-dev-team-cc

A four-agent AI development loop powered by the **Claude Code CLI** — no Anthropic API key needed. Uses your existing Claude Code subscription.

```
Product Owner → Developer → Reviewer → QA → Product Owner
└──────────────── repeats until approved or max iterations ──────┘
```

## How it works

1. **Product Owner** — inspects the codebase, writes a spec with testable acceptance criteria
2. **Developer** — reads the actual files and implements the spec
3. **Reviewer** — reads the changed files and flags issues
4. **QA** — starts the app, runs end-to-end tests against every acceptance criterion
5. **PO** — reads the changed files and QA results, returns a verdict
6. If approved → delivered to you. If not → feedback feeds back into the next iteration (up to `MAX_ITERS` times, then escalates to you)

Each agent is a `claude --print` subprocess with full file and shell access to your project directory.

## Requirements

- [Claude Code CLI](https://claude.ai/code) installed and logged in
- Python 3.8+

Verify Claude Code is working:
```bash
claude --version
```

## Usage

```bash
# Point at your project and give the team a task
export APP_DIR=/path/to/your/project
python3 agent_team.py "Add a /health endpoint that returns uptime"

# Leave the goal blank — the PO will inspect the codebase and pick the next best task
export APP_DIR=/path/to/your/project
python3 agent_team.py

# Tell QA exactly how to start the app (optional — PO figures it out otherwise)
export APP_DIR=/path/to/your/project
export START_CMD="npm run dev"
python3 agent_team.py "Add dark mode"
```

## Configuration

All config is via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_DIR` | script directory | Root of the project the agents work on |
| `START_CMD` | _(auto-detected)_ | Command to start the app for QA testing |
| `MAX_ITERS` | `3` | Max cycles before escalating to you |
| `CLAUDE_BIN` | `claude` | Path to the Claude Code CLI binary |

## Works with any project type

The PO inspects the project structure to understand what it is and how to run it. No configuration needed for common project types — it reads `package.json`, `requirements.txt`, `Makefile`, `Procfile`, `README`, etc.

**Python/FastAPI:**
```bash
export APP_DIR=~/my-api
python3 agent_team.py "Add rate limiting"
```

**Node/Express:**
```bash
export APP_DIR=~/my-node-app
export START_CMD="npm start"
python3 agent_team.py "Add pagination to GET /users"
```

**Any other stack:**
```bash
export APP_DIR=~/any-project
python3 agent_team.py "your task"
```

## Safety

- Agents run shell commands scoped to `APP_DIR` only
- `--dangerously-skip-permissions` is passed to Claude Code so the loop runs without interactive prompts — point `APP_DIR` at a git branch, not production
- Keep `MAX_ITERS` low (default 3) to cap cost and prevent runaway loops

## Example output

```
################################################################
  GOAL: Add a /health endpoint
################################################################
  PROJECT: /Users/you/my-api
  ENGINE:  Claude Code CLI

================================================================
  [CC] PRODUCT OWNER — Planning
================================================================
...spec written...

  ITERATION 1 / 3

================================================================
  [CC] DEVELOPER
================================================================
...files edited...

================================================================
  [CC] REVIEWER
================================================================
...LGTM...

================================================================
  [CC] QA
================================================================
...all criteria PASS...

================================================================
  PO VERDICT: ✅  APPROVED
================================================================

🎉  Done! Delivering to you.
```
