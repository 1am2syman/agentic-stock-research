"""Hermetic defaults: no test may read real OST credentials or touch the network by accident."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_ost_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    monkeypatch.delenv("ECOSOFT_EMAIL", raising=False)
    monkeypatch.delenv("ECOSOFT_PASSWORD", raising=False)
    monkeypatch.setenv("DSE_MEMORY_DIR", str(tmp_path_factory.getbasetemp() / "memory"))
    monkeypatch.delenv("OST_ECOSOFT_USER", raising=False)
    monkeypatch.delenv("OST_ECOSOFT_PASS", raising=False)
    monkeypatch.setenv("OST_ECOSOFT_ENV_FILE", str(tmp_path_factory.getbasetemp() / "no-such-ost.env"))
    monkeypatch.setattr("dse_ai_trading.adapters.ost_ecosoft.DEFAULT_ENV_FILE", tmp_path_factory.getbasetemp() / "no-such-default.env")
