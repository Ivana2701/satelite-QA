"""
ConOps (Concept of Operations) Test Suite
Tests: mode transitions, thresholds, mission mode, AOCS control modes, payload permissions.
"""

import time
import logging
from .base import BaseTestSuite
from lib.report import TestResult

logger = logging.getLogger(__name__)


class ConOpsTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-CONOPS"

    # ConOps mode constants (from FIDL enum OpModes)
    MODE_SAFE = 1
    MODE_SAFE_ENTRY = 2
    MODE_SAFE_CONTROL = 3
    MODE_SAFE_NO_CONTROL = 4
    MODE_IDLE = 5
    MODE_MISSION = 6

    # Event constants (from FIDL enum Events)
    EVT_RESET = 0
    EVT_PERIODIC = 1
    EVT_ENTER_IDLE_FROM_SAFE = 2
    EVT_ENTER_IDLE_FROM_MISSION = 3
    EVT_ENTER_SAFE = 4
    EVT_ENTER_MISSION = 5

    # Threshold types (from FIDL enum ThresholdValueTypes)
    THRESH_DEFAULT = 0
    THRESH_VBATT_SAFE = 1
    THRESH_TBATT_SAFE_LOWER = 2
    THRESH_TBATT_SAFE_UPPER = 3
    THRESH_ANGVEL_MAX = 4
    THRESH_ANGVEL_MIN = 5
    THRESH_ANGVEL_Y_THOM_HIGH = 6
    THRESH_ANGVEL_Y_THOM_LOW = 7

    # ModesWithDefCtrl
    MODE_DEF_SAFE = 0
    MODE_DEF_IDLE = 1

    # SafeBool
    SAFE_FALSE = 0
    SAFE_TRUE = 255

    MODE_NAMES = {
        1: "SAFE", 2: "SAFE_ENTRY", 3: "SAFE_CONTROL",
        4: "SAFE_NO_CONTROL", 5: "IDLE", 6: "MISSION",
    }

    def _get_mode_name(self, mode_val: int) -> str:
        return self.MODE_NAMES.get(mode_val, f"UNKNOWN({mode_val})")

    # ================================================================
    # TC-CONOPS-001: Read Current Operational Mode
    # ================================================================
    def test_001_read_op_mode(self):
        """Verify the current operational mode can be read."""
        def _test():
            resp = self.client.conops_get_op_mode()
            self.assert_success(resp)
            mode = resp['e__OpModes__op_mode'].value
            logger.info(f"  Current ConOps mode: {self._get_mode_name(mode)} ({mode})")
            assert mode in self.MODE_NAMES, f"Unknown mode value: {mode}"
        self._run_test("TC-CONOPS-001", "Read Current Operational Mode", _test)

    # ================================================================
    # TC-CONOPS-002: Transition Safe -> Idle
    # ================================================================
    def test_002_safe_to_idle(self):
        """Transition from SAFE to IDLE mode."""
        def _test():
            # Ensure we are in SAFE first
            resp = self.client.conops_send_event(self.EVT_ENTER_SAFE)
            self.assert_success(resp, "Send ENTER_SAFE event")
            time.sleep(1)

            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            assert mode in (self.MODE_SAFE, self.MODE_SAFE_ENTRY,
                            self.MODE_SAFE_CONTROL, self.MODE_SAFE_NO_CONTROL), \
                f"Expected SAFE mode variant, got {self._get_mode_name(mode)}"

            # Transition to IDLE
            resp = self.client.conops_send_event(self.EVT_ENTER_IDLE_FROM_SAFE)
            self.assert_success(resp, "Send ENTER_IDLE_FROM_SAFE event")
            time.sleep(2)

            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            assert mode == self.MODE_IDLE, \
                f"Expected IDLE({self.MODE_IDLE}), got {self._get_mode_name(mode)}"
        self._run_test("TC-CONOPS-002", "Transition Safe -> Idle", _test)

    # ================================================================
    # TC-CONOPS-003: Transition Idle -> Mission -> Idle (with timeout)
    # ================================================================
    def test_003_mission_mode_timeout(self):
        """Enter MISSION mode with timeout and verify auto-return to IDLE."""
        def _test():
            # Ensure IDLE
            self.client.conops_send_event(self.EVT_ENTER_SAFE)
            time.sleep(1)
            self.client.conops_send_event(self.EVT_ENTER_IDLE_FROM_SAFE)
            time.sleep(2)

            # Enter MISSION with 5-second timeout
            timeout_ms = 5000
            resp = self.client.conops_request_mission_mode_enter(timeout_ms)
            self.assert_success(resp, "Request mission mode enter")

            # Verify we are in MISSION
            time.sleep(1)
            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            assert mode == self.MODE_MISSION, \
                f"Expected MISSION, got {self._get_mode_name(mode)}"

            # Wait for timeout + margin
            logger.info(f"  Waiting {timeout_ms/1000 + 2}s for mission timeout...")
            time.sleep(timeout_ms / 1000 + 2)

            # Verify auto-return to IDLE
            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            assert mode == self.MODE_IDLE, \
                f"Expected auto-return to IDLE, got {self._get_mode_name(mode)}"
        self._run_test("TC-CONOPS-003", "Mission Mode Timeout Auto-Return", _test)

    # ================================================================
    # TC-CONOPS-004: Mission Mode Manual Exit
    # ================================================================
    def test_004_mission_mode_exit(self):
        """Enter and manually exit MISSION mode."""
        def _test():
            # Ensure IDLE
            self.client.conops_send_event(self.EVT_ENTER_SAFE)
            time.sleep(1)
            self.client.conops_send_event(self.EVT_ENTER_IDLE_FROM_SAFE)
            time.sleep(2)

            # Enter MISSION with long timeout
            resp = self.client.conops_request_mission_mode_enter(60000)
            self.assert_success(resp, "Enter mission mode")
            time.sleep(1)

            # Manually exit
            resp = self.client.conops_request_mission_mode_exit()
            self.assert_success(resp, "Exit mission mode")
            time.sleep(2)

            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            assert mode == self.MODE_IDLE, \
                f"Expected IDLE after exit, got {self._get_mode_name(mode)}"
        self._run_test("TC-CONOPS-004", "Mission Mode Manual Exit", _test)

    # ================================================================
    # TC-CONOPS-005: Read All Threshold Values
    # ================================================================
    def test_005_read_thresholds(self):
        """Read all ConOps threshold values."""
        def _test():
            resp = self.client.conops_get_all_thresh_val()
            self.assert_success(resp)
            thresh = resp['s__thresh_vals']
            logger.info(f"  v_batt_safe: {thresh.int32__v_batt_safe} mV")
            logger.info(f"  t_batt_safe_lower: {thresh.int32__t_batt_safe_lower} C")
            logger.info(f"  t_batt_safe_upper: {thresh.int32__t_batt_safe_upper} C")
            logger.info(f"  ang_vel_max: {thresh.int32__ang_vel_max} mrad/s")
            logger.info(f"  ang_vel_low: {thresh.int32__ang_vel_low} mrad/s")
        self._run_test("TC-CONOPS-005", "Read All Threshold Values", _test)

    # ================================================================
    # TC-CONOPS-006: Set and Verify Individual Threshold
    # ================================================================
    def test_006_set_threshold(self):
        """Set a threshold value and verify it persists."""
        def _test():
            # Read original VBATT_SAFE
            orig = self.client.conops_get_thresh_val(self.THRESH_VBATT_SAFE)
            self.assert_success(orig)
            orig_val = orig['int32__thresh_value']

            # Set new value
            test_val = self.config.get('test_parameters', {}).get(
                'conops_safe_vbatt_mv', 6800)
            resp = self.client.conops_set_thresh_val(test_val, self.THRESH_VBATT_SAFE)
            self.assert_success(resp, "Set VBATT_SAFE threshold")

            # Read back
            verify = self.client.conops_get_thresh_val(self.THRESH_VBATT_SAFE)
            self.assert_success(verify)
            new_val = verify['int32__thresh_value']
            self.assert_equal(new_val, test_val, "VBATT_SAFE should match set value")

            # Restore original
            self.client.conops_set_thresh_val(orig_val, self.THRESH_VBATT_SAFE)
        self._run_test("TC-CONOPS-006", "Set and Verify VBATT_SAFE Threshold", _test)

    # ================================================================
    # TC-CONOPS-007: Read Default Control Mode
    # ================================================================
    def test_007_default_control_mode(self):
        """Read the default AOCS control mode for SAFE and IDLE."""
        def _test():
            for mode, name in [(self.MODE_DEF_SAFE, "SAFE"),
                               (self.MODE_DEF_IDLE, "IDLE")]:
                resp = self.client.conops_get_default_control_mode(mode)
                self.assert_success(resp)
                ctrl = resp['s__control_mode']
                logger.info(f"  Default control for {name}: "
                            f"mode={ctrl.e__AocsState__mode.value}")
        self._run_test("TC-CONOPS-007", "Read Default Control Modes", _test)

    # ================================================================
    # TC-CONOPS-008: Force Allow Payloads Flag
    # ================================================================
    def test_008_force_allow_payloads(self):
        """Set and read the force-allow-payloads flag."""
        def _test():
            # Read original
            orig = self.client.conops_get_force_allow_payloads()
            orig_val = orig['e__SafeBool__set_is_allowed'].value

            # Set to TRUE (255)
            resp = self.client.conops_set_force_allow_payloads(self.SAFE_TRUE)
            self.assert_success(resp, "Set force_allow_payloads=TRUE")

            verify = self.client.conops_get_force_allow_payloads()
            val = verify['e__SafeBool__set_is_allowed'].value
            self.assert_equal(val, self.SAFE_TRUE, "Should be TRUE(255)")

            # Restore original
            self.client.conops_set_force_allow_payloads(orig_val)
        self._run_test("TC-CONOPS-008", "Force Allow Payloads Flag", _test)

    # ================================================================
    # TC-CONOPS-009: ConOps Reset Event
    # ================================================================
    def test_009_conops_reset(self):
        """Send RESET event to ConOps state machine and verify initial state."""
        def _test():
            resp = self.client.conops_send_event(self.EVT_RESET)
            self.assert_success(resp, "Send RESET event")
            time.sleep(2)
            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            # After reset, should be in SAFE or SAFE_ENTRY
            assert mode in (self.MODE_SAFE, self.MODE_SAFE_ENTRY), \
                f"Expected SAFE after RESET, got {self._get_mode_name(mode)}"
        self._run_test("TC-CONOPS-009", "ConOps Reset Event", _test)

    # ================================================================
    # TC-CONOPS-010: Invalid Event Handling
    # ================================================================
    def test_010_invalid_transition(self):
        """Verify that invalid mode transitions are rejected gracefully."""
        def _test():
            # Ensure SAFE mode
            self.client.conops_send_event(self.EVT_RESET)
            time.sleep(2)

            # Try ENTER_IDLE_FROM_MISSION while in SAFE (should fail or be rejected)
            resp = self.client.conops_send_event(self.EVT_ENTER_IDLE_FROM_MISSION)
            result = self.client.get_result_value(resp)
            # We expect either ERROR or INVALID_ARGS (not SUCCESS with wrong transition)
            mode_resp = self.client.conops_get_op_mode()
            mode = mode_resp['e__OpModes__op_mode'].value
            # Key assertion: should still be in SAFE, not IDLE
            assert mode in (self.MODE_SAFE, self.MODE_SAFE_ENTRY,
                            self.MODE_SAFE_CONTROL, self.MODE_SAFE_NO_CONTROL), \
                f"Should remain in SAFE after invalid transition, got {self._get_mode_name(mode)}"
        self._run_test("TC-CONOPS-010", "Invalid Transition Handling", _test)
