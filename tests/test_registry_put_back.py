"""What a test registers does not reach the tests after it."""

from __future__ import annotations

import pytest

from openavc.drivers import registry
from tests.registry_put_back import registry_put_back


def _driver(driver_id: str) -> type:
    return type("AcmeWidget", (), {"DRIVER_INFO": {"id": driver_id}})


def test_every_test_runs_inside_it(request):
    assert "_driver_registry_put_back" in request.fixturenames


def test_a_driver_registered_replaced_or_removed_is_put_back():
    kept, replaced = _driver("acme_kept"), _driver("acme_replaced")
    registry.register_driver(kept)
    registry.register_driver(replaced)
    before = dict(registry._DRIVER_REGISTRY)

    with registry_put_back():
        registry.register_driver(_driver("acme_added"))
        registry.register_driver(_driver("acme_replaced"))
        registry.unregister_driver("acme_kept")

    assert registry._DRIVER_REGISTRY == before


def test_a_plugin_s_and_a_manufacturer_s_driver_are_let_go():
    with registry_put_back():
        registry.register_plugin_driver(_driver("acme_plugin_part"), "acme_plugin")
        registry.reserve_driver(_driver("acme_built_in"))

    assert registry.plugin_driver_ids("acme_plugin") == []
    assert not registry.is_reserved_driver("acme_built_in")
    assert not registry.is_driver_registered("acme_plugin_part")


def test_it_is_put_back_after_a_failure():
    with pytest.raises(RuntimeError), registry_put_back():
        registry.register_driver(_driver("acme_added"))
        raise RuntimeError

    assert not registry.is_driver_registered("acme_added")
