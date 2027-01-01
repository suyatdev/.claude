---
phase: review
model_tier: low
branch: feat/agent-model-effort
---

# Helper model and effort live in the agent files

## Spec

Mark wants the model and effort for building, planning and judging to stick without being repeated in
every prompt. Approved 2027-01-01 with `gate confirmed`; Mark chose to stay on Opus in the same chat and
to skip the compliance judge's full review of this card (weekly usage was at about 95%).

| Agent | Model | Effort |
|---|---|---|
| `compliance-judge`, `observability-judge` | `opus` | `xhigh` |
| `Plan` (replaces the built-in of the same name) | `opus` | `xhigh` |
| `builder` (new) | `sonnet` | `high` |
| `pane-echo`, `standards-extractor` | unchanged | unchanged |

- Given no model or effort is passed, when one of the first four agents starts, then it runs on its row above,
  whatever the chat that started it is using.
- Given a skill's template says `general-purpose` for building work, then `builder` is started instead, with no
  model or effort passed. This half is an instruction (`rules/gates.md`), not a lock.

Out of scope: superpowers' own reviewers (they stay `general-purpose`), a hook that enforces the rule, and the
main chat's own model, which only settings or `/model` and `/effort` can set.

## Tasks

- [x] Task 1: agent files (`agents/*.md`)
- [x] Task 2: the rule and the two skill lines
- [x] Task 3: start each agent and record the model and effort it really ran on

## Verification

Start checks, 2027-01-01, Claude Code 2.1.358. Each agent ran `echo $CLAUDE_EFFORT`, from a throwaway project
holding copies of these agent files.

**Started inside a chat** (the Agent tool, no model or effort passed, from a Haiku chat at `low`): all as intended.
Model and effort are read from each run record.

| Agent | Model it ran on | Effort |
|---|---|---|
| `builder` | `claude-sonnet-5-6` | `high` |
| `Plan` | `claude-opus-5-6` | `xhigh` |
| `compliance-judge` | `claude-opus-5-6` | `xhigh` |
| `observability-judge` | `claude-opus-5-6` | `xhigh` |
| control: `standards-extractor`, nothing set | `claude-haiku-5-5` (copied the chat) | `low` (copied) |

`Plan` loaded the file in this change, not the built-in (`isBuiltIn: false` in the run record).

**Started as a terminal pane** (`claude -p --agent <name>`, the command `panes/run-pane-agent.sh` runs):

- Model: followed the agent file (`builder` on Sonnet, `compliance-judge` on Opus, with the default set to Haiku).
- Effort: **did not follow the agent file.** `builder` ran at `xhigh`, the level saved for Sonnet 5.6 in the live
  `settings.json`. Adding `--effort medium` to the command did set it.

Open issue: a paned agent takes its effort from `settings.json`, not its agent file. Fixing it means
`panes/run-pane-agent.sh` passing `--effort`, which was not in the approved change.

Not checked: `Plan` and `observability-judge` started as panes, and whether the new rule is followed in real
`superpowers:subagent-driven-development` work. No repo test suite was found that opens the edited agent, rule or
skill files, so none was run.
