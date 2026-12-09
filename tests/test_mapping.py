"""Model gate tests."""

import pytest

from custom_components.leafstream.mapping import UnsupportedDevice, model_status


@pytest.mark.parametrize(
    ("model", "status"),
    [
        ("NL73K3", "tested"),
        (" NL73K3 ", "tested"),
        ("NL71K1", "untested"),
        ("NL75K1", "untested"),
        ("XYZ9", "unknown"),
        ("nl73k3", "unknown"),
        ("", "unknown"),
    ],
)
def test_model_status(model: str, status: str) -> None:
    assert model_status(model, 10, has_panel_layout=False) == status


@pytest.mark.parametrize("model", ["NL22", "NL55", "NL69"])
def test_panel_models_are_refused(model: str) -> None:
    with pytest.raises(UnsupportedDevice) as err:
        model_status(model, 10, has_panel_layout=False)
    assert err.value.reason == "unsupported_model"
    assert err.value.model == model


@pytest.mark.parametrize("model", ["NL73K3", "XYZ9"])
def test_panel_layout_is_refused_for_any_model(model: str) -> None:
    with pytest.raises(UnsupportedDevice) as err:
        model_status(model, 10, has_panel_layout=True)
    assert err.value.reason == "unsupported_model"


def test_zero_leds_is_refused() -> None:
    with pytest.raises(UnsupportedDevice) as err:
        model_status("NL73K3", 0, has_panel_layout=False)
    assert err.value.reason == "no_leds"
    assert err.value.model == "NL73K3"


def test_one_led_is_accepted() -> None:
    assert model_status("NL73K3", 1, has_panel_layout=False) == "tested"
