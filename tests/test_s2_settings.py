"""Settings the Omni S2 (T2081) reports: state, commands and controls."""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.robovac_mqtt.api.commands import build_command
from custom_components.robovac_mqtt.api.parser import update_state
from custom_components.robovac_mqtt.const import DPS_MAP, UNISETTING_SWITCHES
from custom_components.robovac_mqtt.entity import add_when_reported
from custom_components.robovac_mqtt.models import VacuumState
from custom_components.robovac_mqtt.proto.cloud.clean_param_pb2 import (
    CleanParamRequest,
    CleanParamResponse,
)
from custom_components.robovac_mqtt.proto.cloud.error_code_pb2 import ErrorCode
from custom_components.robovac_mqtt.proto.cloud.station_pb2 import StationRequest
from custom_components.robovac_mqtt.proto.cloud.unisetting_pb2 import (
    UnisettingRequest,
    UnisettingResponse,
)
from custom_components.robovac_mqtt.select import _reported_selects
from custom_components.robovac_mqtt.switch import (
    CornerCleaningSwitchEntity,
    RobotSettingSwitchEntity,
    _reported_switches,
)
from custom_components.robovac_mqtt.utils import decode, encode_message


def _coordinator(state: VacuumState) -> MagicMock:
    c = MagicMock(device_id="dev", device_name="S2", api_type="novel", device_info={})
    c.data = state
    c.last_update_success = True
    c.async_send_command = AsyncMock()
    c.async_set_updated_data = MagicMock(side_effect=lambda s: setattr(c, "data", s))
    c.build_device_command = build_command
    return c


@pytest.mark.parametrize("name", UNISETTING_SWITCHES)
@pytest.mark.parametrize("active", [True, False])
def test_switch_command_touches_only_its_own_setting(name, active):
    """Every other setting must be absent, not sent as off."""
    dps = build_command("set_unisetting", setting=name, active=active, map_id=5)
    req = decode(UnisettingRequest, dps[DPS_MAP["UNSETTING"]])
    field = UNISETTING_SWITCHES[name][0]
    present = {f.name for f, _ in req.ListFields()}
    expected = {field}
    if name == "multi_map" and not active:
        expected.add("multi_map_options")
        assert list(req.multi_map_options.retain.map_id) == [5]
    assert present == expected
    assert getattr(req, field).value is active


def test_multi_map_off_refused_without_a_known_map():
    assert build_command("set_unisetting", setting="multi_map", active=False) == {}
    assert build_command("set_unisetting", setting="nonsense", active=True) == {}


def test_reported_settings_are_read_and_missing_ones_stay_hidden():
    msg = UnisettingResponse(
        ai_see={"value": True},
        pet_mode_sw={"value": False},
        dust_full_remind={"value": 36000},
    )
    state, _ = update_state(VacuumState(), {DPS_MAP["UNSETTING"]: encode_message(msg)})
    assert state.obstacle_ai is True
    assert state.pet_mode is False
    assert state.dust_full_reminder == 36000
    assert {"obstacle_ai", "pet_mode", "dust_full_reminder"} <= state.received_fields
    assert "smart_follow" not in state.received_fields


def _clean_param(dps):
    req = decode(CleanParamRequest, dps[DPS_MAP["CLEANING_PARAMETERS"]])
    assert req.clean_param == req.area_clean_param
    return req.clean_param


def test_water_level_and_corner_mode_keep_each_other():
    p = _clean_param(
        build_command("set_water_level", water_level="High", corner_cleaning="Deep")
    )
    assert (p.mop_mode.level, p.mop_mode.corner_clean) == (2, 1)
    p = _clean_param(
        build_command("set_corner_cleaning", active=True, water_level="High")
    )
    assert (p.mop_mode.level, p.mop_mode.corner_clean) == (2, 1)


def test_other_cleaning_settings():
    p = _clean_param(build_command("set_carpet_strategy", strategy="Avoid"))
    assert p.clean_carpet.strategy == 1
    assert [f.name for f, _ in p.ListFields()] == ["clean_carpet"]
    assert _clean_param(build_command("set_cleaning_passes", passes=2)).clean_times == 2
    assert _clean_param(build_command("set_smart_mode", active=True)).smart_mode_sw.value
    assert build_command("set_cleaning_passes", passes=0) == {}
    assert build_command("set_carpet_strategy", strategy="Fly") == {}


def test_passes_are_read():
    msg = CleanParamResponse(clean_param={"clean_times": 2})
    state, _ = update_state(
        VacuumState(), {DPS_MAP["CLEANING_PARAMETERS"]: encode_message(msg)}
    )
    assert state.cleaning_passes == 2


@pytest.mark.parametrize(
    ("command", "field"),
    [
        ("descale", "go_remove_scale"),
        ("cut_hair", "go_cut_hair"),
        ("self_maintain", "self_maintain"),
    ],
)
def test_dock_jobs(command, field):
    req = decode(StationRequest, build_command(command)[DPS_MAP["GO_HOME"]])
    assert req.manual_cmd.WhichOneof("Cmd") == field


def test_errors_are_reported_ahead_of_warnings():
    msg = ErrorCode(error=[7004], warn=[6])
    state, _ = update_state(VacuumState(), {DPS_MAP["ERROR_CODE"]: encode_message(msg)})
    assert state.error_code == 7004
    assert state.error_message == "MACHINE STUCK"
    clear = encode_message(ErrorCode(last_time=1))
    state, _ = update_state(state, {DPS_MAP["ERROR_CODE"]: clear})
    assert state.error_code == 0


async def test_switches_send_and_update():
    c = _coordinator(VacuumState(received_fields={"pet_mode", "corner_cleaning"}))
    sw = RobotSettingSwitchEntity(c, "pet_mode")
    sw.async_write_ha_state = MagicMock()
    await sw.async_turn_on()
    c.async_send_command.assert_awaited_once()
    assert c.data.pet_mode is True and sw.is_on

    corner = CornerCleaningSwitchEntity(c)
    await corner.async_turn_on()
    assert c.data.corner_cleaning == "Deep" and corner.is_on

    with pytest.raises(HomeAssistantError):
        await RobotSettingSwitchEntity(c, "multi_map").async_turn_off()


def test_controls_appear_once_when_reported():
    c = _coordinator(VacuumState())
    entry, added = MagicMock(), []
    for candidates in (_reported_switches(c), _reported_selects(c)):
        add_when_reported(c, entry, added.extend, candidates)
    assert added == []

    c.data = replace(
        c.data,
        received_fields={"pet_mode", "carpet_strategy"},
        dock_auto_cfg={"dry": {"cfg": "QUICK"}, "wash": {"wash_duration": {}}},
    )
    listeners = [call.args[0] for call in c.async_add_listener.call_args_list]
    for _ in range(2):
        for listener in listeners:
            listener()
    by_id = {e.unique_id: e for e in added}
    assert len(by_id) == len(added)
    assert set(by_id) == {
        "dev_pet_mode",
        "dev_carpet_strategy",
        "dev_auto_detergent",
        "dev_auto_make_disinfectant",
        "dev_wash_duration",
        "dev_dry_mode",
    }
    assert by_id["dev_dry_mode"].current_option == "Quick"
    assert by_id["dev_wash_duration"].current_option == "Short"
    assert not by_id["dev_auto_detergent"].entity_registry_enabled_default
