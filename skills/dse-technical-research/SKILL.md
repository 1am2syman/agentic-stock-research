---
name: dse-technical-research
description: Use for technical-only Dhaka Stock Exchange daily screens, short-term range, recovery, momentum and breakout plans, technical holdings review, frozen X2/P3/P5 paper performance, or reproducing the 13-phase DSE study.
---

# DSE technical research

Resolve this file's real path through symlinks. The repository is two directories above its containing folder. Run commands there with `.venv/bin/dse-technical`. If unavailable, follow [installation and recovery](operations.md). Run `paper` first for current work. It checks the three separate accounts and reports the latest sealed close and any backlog. Never modify a ledger to make a report work.

Choose the requested tasks in [workflows](workflows.md). Read [signal definitions](rules.md) before interpreting trades. For prior conclusions, rejected alternatives, study assumptions or new experiments, consult the [research record](evidence.md) before running simulations. For missing data, recovery, installation and moving machines use [operations](operations.md).

Report the exact close date and Dhaka check time. A saved close can be stale. For “today” or a live decision compare to the last completed DSEX session using the read-only OST status, index date and calendar. Friday and Saturday generally close the market. Confirm exceptions and holidays. If freshness is unknown, label the result dated and withhold live calls. Never invent an opening quote or silently change feeds.

Use price, volume, peer and execution evidence only. Separate conditional watches, broker-confirmed positions and hypothetical paper accounts. Distinguish missing data from a valid empty result. Provide the user a concrete next condition, downside, cash and settlement constraints for each actionable idea. No order placement or journal resets. Keep account inputs and reports private.

For live depth and individual chart checks use [dse-trade-analyst](../dse-trade-analyst/SKILL.md) in read-only mode, keeping only technical evidence. For a separately requested investment or fundamental study use [dse-deep-research](../dse-deep-research/SKILL.md).
