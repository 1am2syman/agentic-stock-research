# Workflows

Run from the repository root. All six commands work without broker credentials on a restored private study. Use the latest verified snapshot. Set DSE_ENGINE to the engine directory if more than one run exists. The console emits JSON except for the replay progress log.

## Daily screen and tomorrow's plan

~~~sh
umask 077
report=$(mktemp -d)
.venv/bin/dse-technical paper
.venv/bin/dse-technical screen --capital 1000000 --top 5 --html "$report/watch.html" > "$report/screen.json"
~~~

Use actual capital when supplied. Otherwise label the ৳1m example. HTML is self-contained, private, and requires a new file. Deliver it over an existing private channel only. The HTML groups expand and collapse by setup. Quote breadth with its valid denominator, DSEX return, regime, missing tickers and date. Identify all seven groups, including empty ones. A ticker can appear in multiple groups. Rank by median turnover within each group. For short-term selections compare spread, reward after costs and liquidity across groups. Do not force a quota or add duplicate allocations.

For each finalist give ticker, style, close, relative volume, performance versus DSEX, support, resistance, conditional trigger, invalidation, objective, estimated net reward/risk and maximum illustrative shares. Mark zero-size, broken, stale or unavailable cases as avoid or wait. Confirm tradability, current spread and broker sale eligibility separately. Summarize paper nominations separately even if they differ from the screen.

## Single stock

~~~sh
.venv/bin/dse-technical stock SHARPIND --capital 1000000
~~~

Report every qualifying setup and its plan. A stock can have no Phase 11 setup and still be a C+R nomination. Check the paper bids separately. For live review check the existing read-only ticker tool's OST depth, time and intraday bars. A partial bar cannot confirm a close. Report a failed trigger as a reason to wait.

## Holdings review

Use an owner-supplied private JSON file. Example with fictional quantities and cost per share in taka, including acquisition fees if available

~~~json
{"cash":75000,"positions":[{"ticker":"SHARPIND","shares":1200,"available":400,"cost":14.7}]}
~~~

~~~sh
.venv/bin/dse-technical portfolio "$HOME/private/holdings.json"
~~~

Use one aggregated line per symbol. Available means broker-confirmed sellable shares. Cash excludes pending credits. The command marks at the close before exit charges and gives gross price change, sector weights, pairwise correlations, locked quantities and support warnings. Report missing maturity dates or unsettled balances explicitly. Do not infer either from an average cost. Flag correlations at or above 0.70, absent observations, concentrated exposures, support breaks and liquidity risks. Explain what is sellable now and which actions must wait. Never apply a hypothetical account's basis or peak to real holdings.

## Forward performance

~~~sh
.venv/bin/dse-technical paper
~~~

Report through date versus latest close, head checksum, processed sessions, missing target days, quote errors, skips, deferred exits, fill spread, buy and sell adverse movement in basis points relative to the quoted opening print, realized profit factor, largest share of gross gains, settled cash, pending credits, value, return, maximum drawdown and completed sales per account. Treat initialization as zero observations. Reviews at 5 and 20 market sessions concern operations and coverage. At 50 closes inspect behaviour. Require both 12 months and 100 closed trades per account before formal comparison. Neither checkpoint proves statistical significance. Compare against the historical base and stress cases in [evidence](evidence.md). For individual fill diagnostics match recent_events to the prior bid or lot and the same day's quote file. Compare the simulated price with its open and displayed levels. Missing depth remains unknown.

## Research request

Read [evidence](evidence.md) first. Use saved results for previously answered questions. For replication follow [operations](operations.md). For a genuinely new question state the claim, unavailable evidence, comparator, eligible dates, costs, stopping rule and failure criterion before running it. Keep separate output. Report common-entry changes separately from portfolio path changes. Record failures alongside improvements. Never promote or change a frozen rule just because a replay wins.
