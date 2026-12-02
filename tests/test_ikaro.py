"""Tests for Comfosplit IKARO HW."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from modbus_connection import IllegalDataAddressError
from modbus_connection.mock import MockModbusUnit, WriteEvent

from idealclima_modbus import (
    DEFAULT_MESSAGE_SPACING,
    DEFAULT_TIMEOUT,
    FanSpeed,
    IkaroHW,
    IkaroMode,
)


@pytest.mark.asyncio
async def test_ikaro_update_and_registers(mock_modbus_unit: MockModbusUnit) -> None:
    """Verify IKARO HW reads ambient temperature and holding settings."""
    mock_modbus_unit.load_raw(
        {
            "input": {46801: 235},
            "holding": {
                28301: 1,
                28302: IkaroMode.COOL,
                28303: FanSpeed.MEDIUM,
                28310: 240,
                28311: 210,
            },
        }
    )

    device = IkaroHW(mock_modbus_unit)
    report = await device.async_update()

    assert report.complete
    assert device.readings.ambient_temperature == pytest.approx(23.5)
    assert device.settings.power is True
    assert device.settings.mode is IkaroMode.COOL
    assert device.settings.fan_speed is FanSpeed.MEDIUM
    assert device.settings.target_temp_cool == pytest.approx(24.0)
    assert device.settings.target_temp_heat == pytest.approx(21.0)


@pytest.mark.asyncio
async def test_ikaro_writes_use_fc16_and_stop_fan_on_off(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify IKARO writes use FC16 and turning off stops the fan by default."""
    events: list[WriteEvent] = []
    mock_modbus_unit.on_write(events.append)

    device = IkaroHW(mock_modbus_unit)
    await device.async_set_mode(IkaroMode.HEAT)
    await device.async_set_fan_speed(FanSpeed.HIGH)
    await device.async_set_target_temp_cool(25.5)
    await device.async_set_target_temp_heat(21.5)
    await device.async_set_power(False)

    assert mock_modbus_unit.holding[28302] == IkaroMode.HEAT
    assert mock_modbus_unit.holding[28310] == 255
    assert mock_modbus_unit.holding[28311] == 215
    assert mock_modbus_unit.holding[28301] == 0
    assert mock_modbus_unit.holding[28303] == FanSpeed.OFF
    assert all(event.function_code == 16 for event in events)


@pytest.mark.asyncio
async def test_ikaro_power_off_without_stopping_fan(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify stop_fan=False leaves register 28303 untouched."""
    mock_modbus_unit.load_raw({"holding": {28301: 1, 28303: FanSpeed.LOW}})

    device = IkaroHW(mock_modbus_unit)
    await device.async_set_power(False, stop_fan=False)

    assert mock_modbus_unit.holding[28301] == 0
    assert mock_modbus_unit.holding[28303] == FanSpeed.LOW


@pytest.mark.asyncio
async def test_ikaro_split_update_readings_and_settings(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify async_update_readings and async_update_settings update independently."""
    mock_modbus_unit.load_raw(
        {
            "input": {46801: 215},
            "holding": {
                28301: 1,
                28302: IkaroMode.HEAT,
                28303: FanSpeed.LOW,
                28310: 240,
                28311: 220,
            },
        }
    )

    device = IkaroHW(mock_modbus_unit)

    readings_report = await device.async_update_readings()
    assert readings_report.complete
    assert device.readings.ambient_temperature == pytest.approx(21.5)

    settings_report = await device.async_update_settings()
    assert settings_report.complete
    assert device.settings.power is True
    assert device.settings.mode is IkaroMode.HEAT
    assert device.settings.fan_speed is FanSpeed.LOW
    assert device.settings.target_temp_heat == pytest.approx(22.0)


@pytest.mark.asyncio
async def test_ikaro_power_on_restores_default_auto_when_fan_unknown(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify async_set_power(True) defaults to AUTO if fan_speed is None."""
    device = IkaroHW(mock_modbus_unit)
    await device.async_set_power(True)

    assert mock_modbus_unit.holding[28301] == 1
    assert mock_modbus_unit.holding[28303] == FanSpeed.AUTO


@pytest.mark.asyncio
async def test_ikaro_power_on_restores_last_active_fan_speed(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify off->on restores the last active fan speed read or set."""
    mock_modbus_unit.load_raw(
        {
            "input": {46801: 225},
            "holding": {
                28301: 1,
                28302: IkaroMode.COOL,
                28303: FanSpeed.MEDIUM,
                28310: 240,
                28311: 210,
            },
        }
    )

    device = IkaroHW(mock_modbus_unit)
    await device.async_update()
    await device.async_set_power(False)
    assert mock_modbus_unit.holding[28303] == FanSpeed.OFF

    await device.async_set_power(True)
    assert mock_modbus_unit.holding[28301] == 1
    assert mock_modbus_unit.holding[28303] == FanSpeed.MEDIUM


@pytest.mark.asyncio
async def test_ikaro_power_on_restore_fan_false_leaves_off(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify restore_fan=False does not write register 28303."""
    mock_modbus_unit.load_raw(
        {
            "holding": {
                28301: 0,
                28302: IkaroMode.COOL,
                28303: FanSpeed.OFF,
                28310: 240,
                28311: 210,
            }
        }
    )

    device = IkaroHW(mock_modbus_unit)
    await device.async_update_settings()

    events: list[WriteEvent] = []
    mock_modbus_unit.on_write(events.append)

    await device.async_set_power(True, restore_fan=False)

    assert mock_modbus_unit.holding[28301] == 1
    assert mock_modbus_unit.holding[28303] == FanSpeed.OFF
    assert [event.address for event in events] == [28301]


@pytest.mark.asyncio
async def test_ikaro_power_on_does_not_rewrite_already_active_fan(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify async_set_power(True) skips 28303 if fan is already active."""
    mock_modbus_unit.load_raw(
        {
            "holding": {
                28301: 0,
                28302: IkaroMode.HEAT,
                28303: FanSpeed.LOW,
                28310: 240,
                28311: 210,
            }
        }
    )

    device = IkaroHW(mock_modbus_unit)
    await device.async_update_settings()

    events: list[WriteEvent] = []
    mock_modbus_unit.on_write(events.append)

    await device.async_set_power(True)

    assert mock_modbus_unit.holding[28301] == 1
    assert mock_modbus_unit.holding[28303] == FanSpeed.LOW
    assert [event.address for event in events] == [28301]


@pytest.mark.asyncio
async def test_ikaro_block_pooling_and_message_spacing(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify IKARO pools contiguous registers and configures RS-485 spacing."""
    device = IkaroHW(mock_modbus_unit)
    assert mock_modbus_unit.message_spacing == DEFAULT_MESSAGE_SPACING
    assert mock_modbus_unit.required_timeout == DEFAULT_TIMEOUT

    with (
        patch.object(
            mock_modbus_unit,
            "read_input_registers",
            wraps=mock_modbus_unit.read_input_registers,
        ) as read_input,
        patch.object(
            mock_modbus_unit,
            "read_holding_registers",
            wraps=mock_modbus_unit.read_holding_registers,
        ) as read_holding,
    ):
        await device.async_update()

    assert [call.args for call in read_input.call_args_list] == [(46801, 1)]
    assert [call.args for call in read_holding.call_args_list] == [
        (28301, 3),
        (28310, 2),
    ]

    IkaroHW(mock_modbus_unit, message_spacing=0.0, timeout=2.5)
    assert mock_modbus_unit.message_spacing == 0.0
    assert mock_modbus_unit.required_timeout == 2.5

    IkaroHW(mock_modbus_unit, timeout=None)
    assert mock_modbus_unit.required_timeout is None


@pytest.mark.asyncio
async def test_ikaro_read_raw_diagnostics(mock_modbus_unit: MockModbusUnit) -> None:
    """Verify async_read_raw() returns merged input and holding registers."""
    mock_modbus_unit.load_raw(
        {
            "input": {46801: 235},
            "holding": {
                28301: 1,
                28302: IkaroMode.COOL,
                28303: FanSpeed.MEDIUM,
                28310: 240,
                28311: 210,
            },
        }
    )

    device = IkaroHW(mock_modbus_unit)
    raw = await device.async_read_raw()

    assert raw == {
        "input": {46801: 235},
        "holding": {
            28301: 1,
            28302: IkaroMode.COOL,
            28303: FanSpeed.MEDIUM,
            28310: 240,
            28311: 210,
        },
    }


@pytest.mark.asyncio
async def test_ikaro_failed_settings_poll_preserves_known_fan_state(
    mock_modbus_unit: MockModbusUnit,
) -> None:
    """Verify a failed settings poll does not revert _known_fan_speed to stale cache."""
    mock_modbus_unit.load_raw(
        {
            "input": {46801: 220},
            "holding": {
                28301: 1,
                28302: IkaroMode.COOL,
                28303: FanSpeed.MEDIUM,
                28310: 240,
                28311: 210,
            },
        }
    )

    device = IkaroHW(mock_modbus_unit)
    await device.async_update()
    await device.async_set_power(False)

    mock_modbus_unit.fail_read(28301, IllegalDataAddressError(2, "holding rejected"))
    report = await device.async_update()
    assert "readings" in report.updated
    assert "settings" in report.failed

    mock_modbus_unit.fail_read(28301, None)
    await device.async_set_power(True)
    assert mock_modbus_unit.holding[28303] == FanSpeed.MEDIUM
