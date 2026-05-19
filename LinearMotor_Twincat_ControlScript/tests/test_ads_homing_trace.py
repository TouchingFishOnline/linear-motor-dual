# -*- coding: utf-8 -*-
"""Tests for the homing ADS trace utility."""

from __future__ import annotations

import unittest

from ads_homing_trace import _csv_row, _read_symbols, _summary_for_change_detection


class FakeTracePyads:
    PLCTYPE_BOOL = object()
    PLCTYPE_LREAL = object()
    PLCTYPE_UDINT = object()
    PLCTYPE_UINT = object()
    PLCTYPE_DINT = object()
    PLCTYPE_SINT = object()
    PLCTYPE_STRING = object()

    @staticmethod
    def PLCTYPE_ARR_USINT(length: int):
        return ("arr-usint", length)


class FakeTracePlc:
    def __init__(self) -> None:
        self.reads = []

    def read_by_name(self, symbol, plc_type):
        self.reads.append((symbol, plc_type))
        if plc_type == ("arr-usint", 81):
            return list(b"HOMING_WITH_HOME_DRIVE\x00")
        raise AssertionError(f"unexpected read type: {plc_type!r}")


class AdsHomingTraceTests(unittest.TestCase):
    def test_string_symbols_are_read_as_raw_byte_arrays(self) -> None:
        plc = FakeTracePlc()

        values, errors = _read_symbols(plc, FakeTracePyads, [("GVL_Status.g_sSupervisorState", "string80")])

        self.assertEqual(errors, [])
        self.assertEqual(values["g_sSupervisorState"], "HOMING_WITH_HOME_DRIVE")
        self.assertEqual(plc.reads, [("GVL_Status.g_sSupervisorState", ("arr-usint", 81))])

    def test_csv_row_includes_raw_pdo_values_needed_for_homing_diagnosis(self) -> None:
        sample = make_homing_sample()

        row = _csv_row(sample)

        self.assertEqual(row["home_controlword_raw"], 0x001F)
        self.assertEqual(row["home_mode_command_raw"], 6)
        self.assertEqual(row["home_statusword_raw"], 0x4237)
        self.assertEqual(row["home_mode_display"], 6)
        self.assertEqual(row["home_digital_inputs_raw"], 3)
        self.assertEqual(row["home_input_bit2"], False)

    def test_change_summary_tracks_raw_pdo_changes(self) -> None:
        sample = make_homing_sample()

        summary = _summary_for_change_detection(sample)

        self.assertEqual(summary["home_controlword_raw"], 0x001F)
        self.assertEqual(summary["home_mode_command_raw"], 6)
        self.assertEqual(summary["home_mode_display"], 6)
        self.assertEqual(summary["home_digital_inputs_raw"], 3)


def make_homing_sample():
    return {
            "sample": 7,
            "timestamp_utc": "2026-05-18T10:26:47Z",
            "elapsed_ms": 1234,
            "read_ok": True,
            "read_errors": [],
            "control": {
                "g_bReqSystemEnable": True,
                "g_bReqStop": False,
                "g_bReqHome": False,
                "g_bReqMotionEnable": False,
            },
            "status": {
                "g_sStatus": "HOME_START",
                "g_sSupervisorState": "HOMING_WITH_HOME_DRIVE",
                "g_sMotionStatus": "MOTION_DISABLED",
                "g_wHomeStatuswordRaw": 0x4237,
                "g_wHomeErrorCode": 0,
                "g_nHomeModeDisplay": 6,
                "g_diHomePositionActual": -109467,
                "g_diHomeVelocityActual": 10020,
                "g_dwHomeDigitalInputsRaw": 3,
                "g_bInputBit2": False,
                "g_wHomeControlwordRaw": 0x001F,
                "g_nHomeModeCommandRaw": 6,
                "g_diHomeTargetPositionRaw": 0,
                "g_diHomeTargetVelocityRaw": 0,
                "g_bHomeTargetReached": False,
                "g_bHomeAttained": False,
                "g_bHomingError": False,
                "g_bHomeFinishedRaw": False,
                "g_bHomeFinished": False,
                "g_bHomeDoneLatched": False,
                "g_bOperationEnabled": True,
                "g_bPermitHomeDriveEnable": True,
                "g_bPermitMotionDriveEnable": False,
                "g_bMotionPositionAdopted": False,
                "g_bMotionDriveReady": False,
                "g_bMotionBusy": True,
                "g_bMotionError": False,
                "g_nMotionErrorID": 0,
                "g_rMotionActualPosition": -108.383,
                "g_rMotionActualVelocity": 10.0,
            },
            "derived": {
                "home_phase": "HOME_COMMAND_ACTIVE",
                "motion_busy_interpretation": "BUSY_WITH_NONZERO_VELOCITY",
            },
        }


if __name__ == "__main__":
    unittest.main()
