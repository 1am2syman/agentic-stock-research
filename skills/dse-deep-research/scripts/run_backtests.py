#!/usr/bin/env python3
"""Command-line entry point for the shared backtests stage."""
from dse_ai_trading.research.backtests import run
from dse_ai_trading.research.inputs import stage_main

if __name__ == "__main__":
    stage_main(run)
