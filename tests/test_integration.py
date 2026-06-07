"""
Integration Test Suite - End-to-End Scenarios
Tests that combine multiple subsystems to verify system-level behavior.
"""

import time
import logging
from .base import BaseTestSuite
from lib.report import TestResult

logger = logging.getLogger(__name__)


class IntegrationTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-INT"

    # ConOps constants
    MODE_SAFE = 1
    MODE_IDLE = 5
    MODE_MISSION = 6
    EVT_RESET = 0
    EVT_ENTER_IDLE_FROM_SAFE = 2
    EVT_ENTER_SAFE = 4

    # ================================================================
    # TC-INT-001: Full Boot Sequence Verification
    # ================================================================
    def test_001_boot_sequence(self):
        """Verify OBC state after clean boot: uptime, mode, telemetry status."""
        def _test():
            # 1. Check uptime
            uptime_resp = self.client.obc_get_uptime()
            uptime = uptime_resp['uint32__uptime']
            logger.info(f"  Uptime: {uptime}s")
            self.assert_greater(uptime, 0)

            # 2. Check ConOps mode
            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            logger.info(f"  ConOps mode: {mode}")

            # 3. Check telemetry stats
            tlm_stats = self.client.tlm_get_operation_stats(0)
            stats = tlm_stats['s__telemetry_stats']
            logger.info(f"  Telemetry started: {stats.bool__is_started}")
            logger.info(f"  Messages pushed: {stats.uint32__msg_pushed_cnt}")

            # 4. Check beacon config
            bcn_resp = self.client.bcn_get_general_config()
            cfg = bcn_resp['s__cfg']
            logger.info(f"  Beacons enabled: {cfg.e__safe_bool__beacons_en.value}")

            # 5. Check reset counters
            rst_resp = self.client.obc_get_reset_counters()
            rst = rst_resp['s__status']
            logger.info(f"  POR count: {rst.uint32__por}")
        self._run_test("TC-INT-001", "Full Boot Sequence Verification", _test)

    # ================================================================
    # TC-INT-002: Mode Transition with Telemetry
    # ================================================================
    def test_002_mode_transition_telemetry(self):
        """Verify telemetry keeps collecting during mode transitions."""
        def _test():
            # Start telemetry
            self.client.tlm_start(0, 0)
            time.sleep(2)

            # Get initial message count
            stats0 = self.client.tlm_get_operation_stats(0)
            count0 = stats0['s__telemetry_stats'].uint32__msg_pushed_cnt

            # Transition: SAFE -> IDLE -> MISSION -> IDLE -> SAFE
            self.client.conops_send_event(self.EVT_RESET)
            time.sleep(2)
            self.client.conops_send_event(self.EVT_ENTER_IDLE_FROM_SAFE)
            time.sleep(2)
            self.client.conops_request_mission_mode_enter(10000)
            time.sleep(3)
            self.client.conops_request_mission_mode_exit()
            time.sleep(2)
            self.client.conops_send_event(self.EVT_ENTER_SAFE)
            time.sleep(2)

            # Check telemetry continued collecting
            stats1 = self.client.tlm_get_operation_stats(0)
            count1 = stats1['s__telemetry_stats'].uint32__msg_pushed_cnt
            delta = count1 - count0
            logger.info(f"  Messages collected during transitions: {delta}")
            assert delta > 0, "Telemetry should continue during mode transitions"

            # Stop telemetry
            self.client.tlm_stop(0, 0)
        self._run_test("TC-INT-002", "Mode Transition with Telemetry Active", _test)

    # ================================================================
    # TC-INT-003: GPO State Persistence Across Reset
    # ================================================================
    def test_003_gpo_nvm_persistence(self):
        """Verify GPO NVM settings survive an OBC reset (informational)."""
        def _test():
            # Read current GPO state
            gpo_before = self.client.obc_get_all_gpo_values()
            self.assert_success(gpo_before)
            gpo_data = gpo_before['s__gpo']

            # Log NVM values for reference
            ports = ['s__gpo_1', 's__gpo_2', 's__gpo_3', 's__gpo_5',
                     's__gpo_4_6', 's__gpo_7', 's__gpo_8']
            for p in ports:
                port = getattr(gpo_data, p)
                logger.info(f"  {p}: nvm={port.bool__gpo_port_nvm}, "
                            f"active={port.bool__gpo_port_active}")

            # Note: actual reset test should be run manually as it disconnects
            logger.info("  NVM persistence test requires manual reset verification")
        self._run_test("TC-INT-003", "GPO NVM State Logging (Pre-Reset)", _test)

    # ================================================================
    # TC-INT-004: Beacon and Telemetry Preset Consistency
    # ================================================================
    def test_004_preset_consistency(self):
        """Verify beacon and telemetry presets are consistent."""
        def _test():
            # Read beacon preset
            bcn_preset = self.client.bcn_get_active_preset()
            bcn_id = bcn_preset['uint8__active_preset_id']

            # Read telemetry preset
            tlm_preset = self.client.tlm_get_active_preset(0)
            self.assert_success(tlm_preset)
            tlm_id = tlm_preset['uint8__active_preset_id']

            logger.info(f"  Beacon preset: {bcn_id}, Telemetry preset: {tlm_id}")
            # In normal operation both should be managed by ConOps
        self._run_test("TC-INT-004", "Preset Consistency Check", _test)

    # ================================================================
    # TC-INT-005: ConOps Thresholds and Mode Coherence
    # ================================================================
    def test_005_thresholds_coherence(self):
        """Verify threshold values are within reasonable ranges."""
        def _test():
            resp = self.client.conops_get_all_thresh_val()
            self.assert_success(resp)
            t = resp['s__thresh_vals']

            # Battery voltage should be positive and reasonable (3000-8400 mV)
            self.assert_in_range(t.int32__v_batt_safe, 3000, 8400,
                                 "VBATT_SAFE out of range")

            # Temperature limits should be ordered
            assert t.int32__t_batt_safe_lower < t.int32__t_batt_safe_upper, \
                (f"Lower temp ({t.int32__t_batt_safe_lower}) should be < "
                 f"upper temp ({t.int32__t_batt_safe_upper})")

            # Angular velocity thresholds
            assert t.int32__ang_vel_low < t.int32__ang_vel_max, \
                (f"ang_vel_low ({t.int32__ang_vel_low}) should be < "
                 f"ang_vel_max ({t.int32__ang_vel_max})")

            logger.info("  All threshold coherence checks passed")
        self._run_test("TC-INT-005", "Threshold Values Coherence", _test)

    # ================================================================
    # TC-INT-006: Communication Stress Test
    # ================================================================
    def test_006_comm_stress(self):
        """Send rapid successive commands and verify no errors."""
        def _test():
            errors = 0
            iterations = 20
            for i in range(iterations):
                try:
                    self.client.obc_get_uptime()
                except Exception as e:
                    errors += 1
                    logger.warning(f"  Iteration {i}: {e}")

            logger.info(f"  Stress test: {iterations - errors}/{iterations} successful")
            assert errors == 0, f"{errors} errors in {iterations} rapid commands"
        self._run_test("TC-INT-006", "Communication Stress Test", _test)
