from __future__ import annotations

from pathlib import Path

from solarpulse.processing.quality_checks import CheckKind, CheckStatus, evaluate
from solarpulse.processing.quality_config import QualityConfig, Threshold, load_quality_config


def test_statuses_follow_thresholds() -> None:
    cfg = QualityConfig(thresholds={"x": Threshold(warn_fraction=0.01, error_fraction=0.1)})
    assert evaluate(cfg, "x", "t", CheckKind.PHYSICAL, "d", 0, 100).status is CheckStatus.PASS
    assert evaluate(cfg, "x", "t", CheckKind.PHYSICAL, "d", 5, 100).status is CheckStatus.WARN
    assert evaluate(cfg, "x", "t", CheckKind.PHYSICAL, "d", 20, 100).status is CheckStatus.FAIL


def test_heuristic_checks_never_fail() -> None:
    cfg = QualityConfig(thresholds={"x": Threshold(warn_fraction=0.0, error_fraction=0.0)})
    r = evaluate(cfg, "x", "t", CheckKind.HEURISTIC, "d", 100, 100)
    assert r.status is CheckStatus.WARN


def test_empty_table_passes() -> None:
    r = evaluate(QualityConfig(), "negative_power", "t", CheckKind.HEURISTIC, "d", 0, 0)
    assert r.status is CheckStatus.PASS and r.fraction == 0.0


def test_yaml_override(tmp_path: Path) -> None:
    p = tmp_path / "q.yaml"
    lines = [
        "irradiance_max_kw_m2: 1.2",
        "thresholds:",
        "  quarantined_rows:",
        "    warn_fraction: 0",
        "    error_fraction: 0",
    ]
    p.write_text("\n".join(lines) + "\n")
    cfg = load_quality_config(p)
    assert cfg.irradiance_max_kw_m2 == 1.2
    assert cfg.threshold("quarantined_rows").error_fraction == 0
