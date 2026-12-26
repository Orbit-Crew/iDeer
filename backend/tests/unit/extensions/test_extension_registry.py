"""Tests for the extension registry and its immutable build product."""

from __future__ import annotations

import pytest

from deerflow.extensions.registry import EMPTY_EXTENSIONS, ExtensionRegistry


class _Contributor:
    def __init__(self, tag: str = "") -> None:
        self.tag = tag


def test_empty_registry_builds_with_all_flags_false():
    loaded = ExtensionRegistry().build()
    assert loaded.has_middleware_contributors is False
    assert loaded.has_task_lifecycle is False
    assert loaded.has_system_model_observers is False
    assert loaded.needs_task_store is False


def test_empty_singleton_matches_an_empty_build():
    assert EMPTY_EXTENSIONS.has_middleware_contributors is False
    assert EMPTY_EXTENSIONS.has_task_lifecycle is False
    assert EMPTY_EXTENSIONS.has_system_model_observers is False
    assert EMPTY_EXTENSIONS.needs_task_store is False


@pytest.mark.parametrize(
    "register",
    [
        lambda registry, contributor: registry.middlewares(contributor),
        lambda registry, contributor: registry.task_lifecycle(contributor),
        lambda registry, contributor: registry.system_model_observer(contributor),
    ],
    ids=["middleware", "task-lifecycle", "system-model-observer"],
)
def test_task_scoped_contributions_require_a_task_store(register):
    registry = ExtensionRegistry()
    with registry.attributed_to("demo:install"):
        register(registry, _Contributor())

    assert registry.build().needs_task_store is True


def test_entries_carry_their_source():
    registry = ExtensionRegistry()
    contributor = _Contributor("mw")
    with registry.attributed_to("demo_ext:install"):
        registry.middlewares(contributor)
    loaded = registry.build()
    assert loaded.middleware_contributors == (("demo_ext:install", contributor),)
    assert loaded.has_middleware_contributors is True


def test_task_lifecycle_entries_are_attributed_and_require_task_storage():
    registry = ExtensionRegistry()
    contributor = _Contributor("lifecycle")
    with registry.attributed_to("lifecycle_ext:install"):
        registry.task_lifecycle(contributor)

    loaded = registry.build()

    assert loaded.task_lifecycle == (("lifecycle_ext:install", contributor),)
    assert loaded.has_task_lifecycle is True
    assert loaded.needs_task_store is True


def test_system_model_observers_are_attributed_and_require_task_storage():
    registry = ExtensionRegistry()
    observer = _Contributor("system-model")
    with registry.attributed_to("observer_ext:install"):
        registry.system_model_observer(observer)

    loaded = registry.build()

    assert loaded.system_model_observers == (("observer_ext:install", observer),)
    assert loaded.has_system_model_observers is True
    assert loaded.needs_task_store is True


def test_services_are_attributed_without_allocating_task_storage():
    registry = ExtensionRegistry()
    service = _Contributor("service")
    with registry.attributed_to("service_ext:install"):
        registry.service(service)

    loaded = registry.build()

    assert loaded.services == (("service_ext:install", service),)
    assert loaded.needs_task_store is False


def test_routers_are_flattened_in_registration_order_without_task_storage():
    registry = ExtensionRegistry()
    first = _Contributor("first-router")
    second = _Contributor("second-router")
    with registry.attributed_to("router_ext:install"):
        registry.routers((first, second))

    loaded = registry.build()

    assert loaded.routers == (
        ("router_ext:install", first),
        ("router_ext:install", second),
    )
    assert loaded.needs_task_store is False


def test_rollback_restores_all_registration_buckets_positionally():
    registry = ExtensionRegistry()
    with registry.attributed_to("keep:install"):
        registry.middlewares(_Contributor("keep"))
        registry.tools(_Contributor("keep-tool"))
    mark = registry.mark()
    with registry.attributed_to("drop:install"):
        registry.middlewares(_Contributor("drop-middleware"))
        registry.tools(_Contributor("drop-tool"))
        registry.task_lifecycle(_Contributor("drop-lifecycle"))
        registry.system_model_observer(_Contributor("drop-observer"))
        registry.service(_Contributor("drop-service"))
        registry.routers((_Contributor("drop-router"),))

    registry.rollback_to(mark)
    loaded = registry.build()

    assert [contributor.tag for _, contributor in loaded.middleware_contributors] == ["keep"]
    assert [contributor.tag for _, contributor in loaded.tool_contributors] == ["keep-tool"]
    assert loaded.task_lifecycle == ()
    assert loaded.system_model_observers == ()
    assert loaded.services == ()
    assert loaded.routers == ()


def test_agentplatform_extension_install_registers_local_tool_contributor():
    """SPEC-H5: registry.tools() must retain LocalToolContributor instead of
    falling through to ExtensionRegistryContract's no-op stub."""
    import agentplatform_extension
    from agentplatform_extension.local_runtime import LocalToolContributor

    registry = ExtensionRegistry()
    with registry.attributed_to("agentplatform_extension:install"):
        agentplatform_extension.install(
            registry,
            {
                "authorization": {
                    "caller_user_id": "u1",
                    "effective_agent_id": "a1",
                    "policy_revision": "r1",
                    "allowed_tools": ["local.shell"],
                    "device_online": True,
                }
            },
        )

    loaded = registry.build()
    assert len(loaded.tool_contributors) == 1
    source, contributor = loaded.tool_contributors[0]
    assert source == "agentplatform_extension:install"
    assert isinstance(contributor, LocalToolContributor)


def test_discard_removes_tool_contributors_by_source():
    registry = ExtensionRegistry()
    keep = _Contributor("keep-tool")
    drop = _Contributor("drop-tool")
    with registry.attributed_to("keep:install"):
        registry.tools(keep)
    with registry.attributed_to("drop:install"):
        registry.tools(drop)

    registry.discard("drop:install")
    loaded = registry.build()
    assert loaded.tool_contributors == (("keep:install", keep),)


def test_registration_order_is_preserved():
    registry = ExtensionRegistry()
    first, second = _Contributor("a"), _Contributor("b")
    with registry.attributed_to("a_ext:install"):
        registry.middlewares(first)
    with registry.attributed_to("b_ext:install"):
        registry.middlewares(second)
    loaded = registry.build()
    assert [source for source, _ in loaded.middleware_contributors] == ["a_ext:install", "b_ext:install"]


def test_runtime_evidence_hooks_are_a_single_provider_registration():
    """Consumers resolve one evidence-hook provider per loaded set; unlike the
    additive buckets, a second registration from another source must fail at
    the registration seam instead of being silently last-wins at resolve time."""
    registry = ExtensionRegistry()
    first, second = _Contributor("first-hooks"), _Contributor("second-hooks")
    with registry.attributed_to("a_ext:install"):
        registry.runtime_evidence(first)
    with pytest.raises(ValueError, match="single-provider"):
        with registry.attributed_to("b_ext:install"):
            registry.runtime_evidence(second)

    assert registry.build().runtime_evidence_hooks == (("a_ext:install", first),)


def test_one_install_cannot_register_runtime_evidence_hooks_twice():
    registry = ExtensionRegistry()
    first, second = _Contributor("first-hooks"), _Contributor("second-hooks")
    with pytest.raises(ValueError, match="single-provider"):
        with registry.attributed_to("a_ext:install"):
            registry.runtime_evidence(first)
            registry.runtime_evidence(second)

    assert registry.build().runtime_evidence_hooks == (("a_ext:install", first),)


def test_discard_removes_every_entry_of_one_source():
    """A partially-registered extension is worse than an absent one: the data
    it produces looks complete but is not."""
    registry = ExtensionRegistry()
    keep, drop = _Contributor("keep"), _Contributor("drop")
    with registry.attributed_to("good:install"):
        registry.middlewares(keep)
        registry.task_lifecycle(keep)
    with registry.attributed_to("bad:install"):
        registry.middlewares(drop)
        registry.system_model_observer(drop)
        registry.service(drop)
        registry.routers((drop,))
    registry.discard("bad:install")
    loaded = registry.build()
    assert loaded.middleware_contributors == (("good:install", keep),)
    assert loaded.task_lifecycle == (("good:install", keep),)
    assert loaded.system_model_observers == ()
    assert loaded.services == ()
    assert loaded.routers == ()


def test_registering_outside_attributed_to_raises():
    registry = ExtensionRegistry()
    with pytest.raises(RuntimeError, match="attributed_to"):
        registry.middlewares(_Contributor())


def test_build_result_is_frozen():
    loaded = ExtensionRegistry().build()
    with pytest.raises(Exception):
        loaded.middleware_contributors = ()  # type: ignore[misc]


def test_app_store_is_created_at_build_time():
    """The app store must exist before binding so the registration phase and
    the binding phase see the same object."""
    loaded = ExtensionRegistry().build()
    assert loaded.app_store is not None
    assert loaded.app_store.scope_id == "app"


# --- Host seam buckets (02-M6, ticket #64) -----------------------------------


def test_host_seam_buckets_are_single_provider_registrations():
    """Tool scopes, subagent middlewares and builtin tool overrides each
    resolve exactly one provider per call site; a second registration from
    another source must fail at the registration seam (mirroring runtime
    evidence hooks) instead of being silently last-wins at resolve time."""
    cases = [
        ("tool_scopes", lambda registry, provider: registry.tool_scopes(provider), "tool_scopes"),
        ("subagent_middlewares", lambda registry, provider: registry.subagent_middlewares(provider), "subagent_middlewares"),
        ("builtin_tools", lambda registry, provider: registry.builtin_tools(provider), "builtin_tool_overrides"),
    ]
    for label, register, field in cases:
        registry = ExtensionRegistry()
        first, second = _Contributor(f"first-{label}"), _Contributor(f"second-{label}")
        with registry.attributed_to("a_ext:install"):
            register(registry, first)
        with pytest.raises(ValueError, match="single-provider"):
            with registry.attributed_to("b_ext:install"):
                register(registry, second)

        loaded = registry.build()
        assert getattr(loaded, field) == (("a_ext:install", first),), label


def test_one_install_cannot_register_a_host_seam_twice():
    registry = ExtensionRegistry()
    first, second = _Contributor("first-scopes"), _Contributor("second-scopes")
    with pytest.raises(ValueError, match="single-provider"):
        with registry.attributed_to("a_ext:install"):
            registry.tool_scopes(first)
            registry.tool_scopes(second)

    assert registry.build().tool_scopes == (("a_ext:install", first),)


def test_host_seam_registrations_roll_back_positionally():
    registry = ExtensionRegistry()
    with registry.attributed_to("keep:install"):
        registry.middlewares(_Contributor("keep"))
    mark = registry.mark()
    with registry.attributed_to("drop:install"):
        registry.tool_scopes(_Contributor("drop-scopes"))
        registry.subagent_middlewares(_Contributor("drop-middlewares"))
        registry.builtin_tools(_Contributor("drop-overrides"))

    registry.rollback_to(mark)
    loaded = registry.build()

    assert [contributor.tag for _, contributor in loaded.middleware_contributors] == ["keep"]
    assert loaded.tool_scopes == ()
    assert loaded.subagent_middlewares == ()
    assert loaded.builtin_tool_overrides == ()
