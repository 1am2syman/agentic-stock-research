# Installation and recovery

## Software and data

From a fresh checkout with Python 3.11+ and uv, run `DSE_DEV=1 ./install.sh`, then `.venv/bin/python -m pytest -q`. The installer links all three skills into Pi and Antigravity. Open a new session or run `/reload`. Check `.venv/bin/dse-technical --help`. The verified December study environment used Python 3.13, pandas 3.1.2 and NumPy 2.5.5. Use matching versions for exact comparisons.

Git contains rules, evidence, code and tests. Private market data, journals, account files, broker credentials, local service units and generated reports remain outside Git. A new user with only daily CSVs can run the [original discovery study](../../README.md#technical-edge-discovery-and-paper-replay). The frozen experiment requires the original private inputs. Never manufacture a missing journal to make it run.

By default the CLI looks under `${XDG_DATA_HOME:-$HOME/.local/share}/agentic-stock-research/runs/*/engine` for a single Phase 13 protocol. Select explicitly with `export DSE_ENGINE=/absolute/path/to/engine` or `dse-technical --engine /absolute/path/to/engine paper`. The parent of engine also contains the private web directory. Preserve directory names. The daily screen checks the recorded fingerprint and restores verified exceptional sessions. `paper` checks chain integrity, source links, quote digests, model identity and account balances. Keep independent copies of head checksums, since local chains alone cannot detect a truncated tail. A response with zero sessions is an initialization, not a trading result.

## Replicate the historical simulations

Run from the installed checkout with a trusted original engine selected. Use an empty destination outside that engine. A full run can take tens of minutes and several GB. Keep assertions enabled. No network collection, current orders or forward ledger writes occur.

~~~sh
umask 077
mkdir -p "$HOME/.cache"
work=$(mktemp -d "$HOME/.cache/dse-replay.XXXXXXXX")
.venv/bin/dse-technical replay "$work/check" --last-only
.venv/bin/dse-technical verify "$work/check" --last-only
.venv/bin/dse-technical replay "$work/full"
.venv/bin/dse-technical verify "$work/full"
~~~

The short run rebuilds Phase 13 using the existing Phase 10 verified tables and Phase 12 results and isolated entries. The full run rebuilds both discovery locks, accumulation, the Phase 3 plan and the primary historical simulations through Phase 13. The replay uses paired.json, ost and archive histories, original final and reverse locks for source validation, phase3 through phase13 protocols, Phase 3 and 4 minute captures, the 28 December Phase 3 close directory and journal record, Phase 10 special sessions and Phase 11 five-minute bars. See [the ordered commands](../../src/dse_ai_trading/research/edge/reproduce.py). It reuses captured inputs. It cannot recreate the original live market or later paper observations. Historical web packages, ad hoc investigations and legacy dashboards are separate deliverables.

A successful run writes complete.json. The separate verify command compares representative files across the original phases and checks every Phase 13 table. For Phase 2 the preserved reference is accumulation/results. For Phase 4 use phase4/study plus phase4/additional by case and arm on each feed. The original phase4/results is an earlier trial with different eligibility. Verification requires those original reference files. For a manual final-stage check compare the following to the preserved study. Investigate any difference before relying on conclusions. Never copy replay output over original files.

~~~sh
for file in results trades paths paired stops; do
  cmp "$DSE_ENGINE/phase13/$file.csv" "$work/full/phase13/$file.csv" || exit 1
done
~~~

## Move or restore a private run

1. Pick a quiet window after capture. Record the Git revision and dependency versions, save `dse-technical paper` privately, and inventory `systemctl --user list-timers --all` and `systemctl --user cat` for each timer and service below. Preserve these files privately. Never place machine paths, environment secrets, raw bars or holdings in Git.
2. Snapshot the entire run directory including engine and web on approved private storage. Include all journals, locks, protocols, original run scripts and depth files. Use an encrypted transport or volume. Keep the source. Verify file hashes on both copies, for example with the following Linux commands and a manifest stored outside the tree.

~~~sh
(cd "$SOURCE_RUN" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$MANIFEST"
(cd "$RESTORED_RUN" && sha256sum --check --quiet "$MANIFEST")
~~~

3. Install the matching revision, select the restored engine, compare `paper` head and balances with your independent copy, run `screen`, then the short replay. Restore read-only OST credentials separately using the existing [trade analyst setup](../dse-trade-analyst/SKILL.md). Do not print credentials. No broker session is needed for offline commands.
4. For an authorized migration, restore user units with the new absolute working directory, Python executable and engine paths. Keep one active collector. Verify with `systemd-analyze --user verify` before `systemctl --user daemon-reload`. Enable timers only after the old writers have stopped. The existing machine needs no changes. The repository publisher can replace the old run-local publisher on migration using `.venv/bin/python -m dse_ai_trading.research.edge.archive.phase13_publish "$DSE_ENGINE/phase13"` from the checkout. This updates private HTML and a downloadable research archive. Inspect permissions and routes before sharing anything.

## Scheduled work and failures

Sunday through Thursday, Asia/Dhaka. Inspect `systemctl --user list-timers --all 'dse-*'` and `journalctl --user -u NAME.service -n 40` for the relevant name. Each service runs the indicated module under `dse_ai_trading.research.edge` with the absolute engine path. Keep a private umask of 0077 and the same Python environment.

| Unit stem | Dhaka time | Module and purpose |
|---|---|---|
| dse-phase5-quotes | Every five minutes during 10 plus 11:00 and 11:10 | phase5_quotes, earlier quote study |
| dse-phase13-depth | 10:01:02 | phase13_depth, prior nominations and exit ladders, no delayed catch-up |
| dse-phase3-monitor | 15:30 | close_capture, also supply today's Dhaka ISO date after confirmed close |
| dse-phase6-paper | 16:00 | phase6_paper, earlier simulations |
| dse-phase13-paper | 16:15 | phase13_paper then dashboard publisher |

If a day is missing, distinguish a closed market from a failed capture via DSEX history. A green timer does not prove coverage. Report unprocessed closes and missing quotes. Do not replay an opening from later candles. If bars exist without a linked journal entry, retain both directories, verify chronology and hashes, and investigate interrupted capture before restarting. If history or protocol changes, preserve the original branch and isolate any proposed successor. Do not edit a checksum or silently reseal a chain. Never treat a schedule as proof of settlement.
