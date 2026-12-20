from __future__ import annotations

from pathlib import Path

import yaml


def test_intranet_config_uses_deerflow_runtime_paths_and_default_deny_network() -> None:
    config_path = Path(__file__).resolve().parents[4] / "config.intranet.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    assert config["models"][0]["use"].startswith("deerflow.")
    assert config["sandbox"]["use"].startswith("deerflow.")
    assert config["sandbox"]["network"] == {
        "mode": "isolated",
        "allow_domains": [],
        "approval": "deny",
    }
    platform_tool_names = {"read_document", "analyze_code_evidence"}
    runtime_tool_paths = [tool["use"] for tool in config["tools"] if tool["name"] not in platform_tool_names]
    assert runtime_tool_paths
    assert all(path.startswith("deerflow.") for path in runtime_tool_paths)


def test_intranet_config_loop_detection_gives_bash_override_below_recursion_ceiling() -> None:
    """Intranet deployments keep strict 30/50 defaults for non-bash tools while
    giving bash calibrated headroom for skill workflows (e.g. data-report)
    without letting bash exceed the ~82-turn lead-agent recursion_limit=1000
    ceiling."""
    from deerflow.agents.middlewares.loop_detection_middleware import LoopDetectionMiddleware
    from deerflow.config.app_config import AppConfig

    config_path = Path(__file__).resolve().parents[4] / "config.intranet.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    app_config = AppConfig.model_validate(raw)

    ld = app_config.loop_detection
    assert ld.enabled is True
    assert ld.tool_freq_warn == 30
    assert ld.tool_freq_hard_limit == 50
    assert set(ld.tool_freq_overrides) == {"bash"}

    bash_override = ld.tool_freq_overrides["bash"]
    assert bash_override.warn == 45
    assert bash_override.hard_limit == 65
    assert app_config.max_recursion_limit == 1000
    assert bash_override.hard_limit < 82  # hard-stops before 1000-superstep lead recursion ceiling

    mw = LoopDetectionMiddleware.from_config(ld)
    assert mw._tool_freq_overrides["bash"] == (45, 65)
    assert mw._tool_freq_window == 65
