"""Regression: a foreign skills-cache reset must not leak into the next test.

``prompt._skills_cache_reset_tracker`` is process-wide. A test that observes the
shared marker and then sees another process publish a new generation leaves a
stale observation behind; without per-test isolation (``tests/conftest.py``
``_reset_skills_cache_reset_tracker``) the next test's first cache lookup would
retire a cache it had just seeded. The two tests below must run in file order.
"""

from types import SimpleNamespace

from deerflow.agents.lead_agent import prompt as prompt_module
from deerflow.config.shared_reset_marker import resolve_shared_config_path


def test_foreign_publication_leaves_stale_tracker_observation():
    tracker = prompt_module._skills_cache_reset_tracker
    tracker.reset()
    prompt_module._check_shared_skills_cache_reset()  # adopt the current marker
    # Another "process" publishes; this tracker never noted the generation.
    assert prompt_module.SKILLS_CACHE_RESET_MARKER.publish(resolve_shared_config_path()) is not None
    # Make the next lookup poll instead of being throttled for a second.
    tracker._last_poll_at = None


def test_next_test_keeps_its_seeded_cache_despite_previous_foreign_publication():
    with prompt_module._enabled_skills_lock:
        prompt_module._enabled_skills_cache = [SimpleNamespace(name="seeded")]
        prompt_module._enabled_skills_refresh_active = False
        prompt_module._enabled_skills_refresh_event.clear()

    event = prompt_module._ensure_enabled_skills_cache()

    assert event.is_set()
    with prompt_module._enabled_skills_lock:
        assert prompt_module._enabled_skills_refresh_active is False
