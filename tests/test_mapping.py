"""Model gate and mapper selection tests."""

import pytest

from custom_components.leafstream.mapping import IndexMapper, UnsupportedDevice, select_mapper


def test_index_mapper_ids_are_identity() -> None:
    assert list(IndexMapper(4).ids()) == [0, 1, 2, 3]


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
def test_select_mapper_status(model: str, status: str) -> None:
    selection = select_mapper(model, 10, has_panel_layout=False)
    assert selection.status == status
    assert selection.mapper.led_count == 10
    assert list(selection.mapper.ids()) == list(range(10))


@pytest.mark.parametrize("model", ["NL22", "NL55", "NL69"])
def test_panel_models_are_refused(model: str) -> None:
    with pytest.raises(UnsupportedDevice) as err:
        select_mapper(model, 10, has_panel_layout=False)
    assert err.value.reason == "unsupported_model"
    assert err.value.model == model


@pytest.mark.parametrize("model", ["NL73K3", "XYZ9"])
def test_panel_layout_is_refused_for_any_model(model: str) -> None:
    with pytest.raises(UnsupportedDevice) as err:
        select_mapper(model, 10, has_panel_layout=True)
    assert err.value.reason == "unsupported_model"


def test_zero_leds_is_refused() -> None:
    with pytest.raises(UnsupportedDevice) as err:
        select_mapper("NL73K3", 0, has_panel_layout=False)
    assert err.value.reason == "no_leds"
    assert err.value.model == "NL73K3"


def test_one_led_is_accepted() -> None:
    assert select_mapper("NL73K3", 1, has_panel_layout=False).mapper.led_count == 1
