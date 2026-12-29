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
        "proxy_image": "ideer-sandbox-network-proxy:latest",
    }
    assert "ghcr.io" not in config["sandbox"]["network"]["proxy_image"]
    platform_tool_names = {
        "read_document",
        "start_zeroing_run",
        "confirm_zeroing_run",
        "check_zeroing_run",
        "analyze_code_evidence",
        "read_binary_hex",
        "code_interpreter",
        "data_analyzer",
        "read_dat",
        "parse_dat",
    }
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


def test_default_and_intranet_configs_apply_50pct_64k_floor_and_16k_output_cap() -> None:
    """Both templates default to effective summarization threshold
    max(50% * context_window, 64000) via `min_tokens` (never a separate OR
    `tokens` clause that would fire at 64K on 1M models), and intranet default
    model sets max_tokens >= 16384."""
    from deerflow.config.app_config import AppConfig

    repo_root = Path(__file__).resolve().parents[4]
    for name in ("config.example.yaml", "config.intranet.yaml"):
        raw = yaml.safe_load((repo_root / name).read_text(encoding="utf-8"))
        app_config = AppConfig.model_validate(raw)
        triggers = app_config.summarization.trigger
        assert isinstance(triggers, list) and len(triggers) == 1, name
        clause = triggers[0]
        assert clause.type == "fraction", name
        assert clause.value == 0.5, name
        assert clause.min_tokens == 64000, name

    intranet_raw = yaml.safe_load((repo_root / "config.intranet.yaml").read_text(encoding="utf-8"))
    assert intranet_raw["models"][0]["max_tokens"] >= 16384


def test_config_version_bumped_and_helm_versions_synchronized() -> None:
    """Schema changes bump config.example.yaml and both Helm config_version places."""
    repo_root = Path(__file__).resolve().parents[4]
    example = yaml.safe_load((repo_root / "config.example.yaml").read_text(encoding="utf-8"))
    values = yaml.safe_load((repo_root / "deploy/helm/deer-flow/values.yaml").read_text(encoding="utf-8"))
    chart_config = yaml.safe_load(values["config"])
    readme = (repo_root / "deploy/helm/deer-flow/README.md").read_text(encoding="utf-8")

    assert example["config_version"] >= 47
    assert chart_config["config_version"] == example["config_version"]
    assert f"config_version: {example['config_version']}" in readme
