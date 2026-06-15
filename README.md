# ai-dev-team-cc

A four-agent AI development loop powered by the **Claude Code CLI** — no Anthropic API key needed. Uses your existing Claude Code subscription.

```
Product Owner → Developer → [Validator] → Reviewer ┐
                                              QA    ├─ parallel
                            └─────────── PO judges ┘
└──────────────── repeats until approved or MAX_ITERS ──────┘
```

## How it works

1. **Product Owner** — inspects the codebase, writes a spec with testable acceptance criteria
2. **You** — review the spec and choose `y` to proceed, `n` to abort, or `edit` to revise it
3. **Developer** — reads files, implements the spec, commits to a feature branch
4. **Validator** _(optional)_ — runs your linter/tests as a hard gate before review
5. **Reviewer + QA** — run in parallel; Reviewer reads the diff, QA starts the app and tests every criterion
6. **PO** — reads the actual changed files and QA results, returns a JSON verdict
7. If approved → delivered to you with the branch ready to merge. If not → feedback is compressed and fed back (up to `MAX_ITERS` times, then escalates to you)

## Requirements

- [Claude Code CLI](https://claude.ai/code) installed and logged in
- Python 3.8+
- Project should be a git repo (for branching + rollback)

```bash
claude --version   # verify it works
```

## Usage

```bash
export APP_DIR=/path/to/your/project
python3 agent_team.py "Add a /health endpoint that returns uptime"

# Let the PO choose what to work on
python3 agent_team.py

# With optional overrides
export START_CMD="npm run dev"       # how QA starts the app
export VALIDATE_CMD="npm run lint"   # hard gate after Dev
python3 agent_team.py "Add pagination"
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_DIR` | script directory | Root of the project |
| `START_CMD` | _(auto-detected)_ | Command to start the app for QA |
| `VALIDATE_CMD` | _(none)_ | Linter/test command run after Dev as a hard gate |
| `MAX_ITERS` | `3` | Max cycles before escalating to you |
| `CLAUDE_BIN` | `claude` | Path to the Claude Code CLI binary |

## What happens with git

- A branch `ai-dev/task-{timestamp}` is created before any work starts
- The Dev agent commits directly to that branch
- On approval you get instructions to review and merge
- On failure the branch survives so you can inspect or delete it

```bash
# Review what the agents did
git diff main..ai-dev/task-1234567890

# Merge if happy
git merge ai-dev/task-1234567890

# Discard if not
git branch -D ai-dev/task-1234567890
```

## Works with any project type

The PO inspects the project to understand what it is and how to run it. No config needed for common stacks.

```bash
# Python/FastAPI
export APP_DIR=~/my-api && python3 agent_team.py "Add rate limiting"

# Node/Express
export APP_DIR=~/my-app && export START_CMD="npm start" && python3 agent_team.py "Add dark mode"

# Anything else
export APP_DIR=~/any-project && python3 agent_team.py "your task"
```

## Safety

- Agents run scoped to `APP_DIR` only
- `--dangerously-skip-permissions` is used so the loop runs unattended — point `APP_DIR` at a branch copy, not production
- Git branching means main is never touched directly
- `MAX_ITERS` caps runaway loops

## vs. industry tools

| | This | Devin / SWE-agent | CrewAI |
|--|--|--|--|
| Cost | Existing CC plan | Separate billing | API billing |
| Git branching | ✅ | ✅ | ❌ |
| Parallel agents | ✅ | ❌ | ❌ |
| Validation gate | ✅ | ✅ | ❌ |
| Human checkpoints | ✅ | ✅ | ❌ |
| Browser access | ❌ | ✅ | ❌ |
