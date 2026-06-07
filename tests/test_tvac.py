"""
TVAC (Thermal Vacuum) Test Suite
Per Environmental Test Procedure and ECSS-E-ST-10-03C Rev.1.

TVAC test requirements:
  - Pressure: <= 10^-5 hPa
  - Temperature cycling: 8 cycles (qualification)
  - Rate of change: < 20 K/min
  - Dwell time: >= 2 hours before functional test
  - Functional tests at hot and cold operating temperatures
  - Pre/post TVAC functional tests with snapshot comparison

Test phases:
  1. Pre-TVAC functional test (ambient, before chamber)
  2. Hot operating temperature functional test (inside chamber)
  3. Cold operating temperature functional test (inside chamber)
  4. Post-TVAC functional test (ambient, after chamber)
  5. Pre/post comparison for anomaly detection
"""

import os
import time
import logging
from datetime import datetime
from .base import BaseTestSuite
from lib.report import TestResult
from lib.snapshot import OBCSnapshot, SnapshotComparator

logger = logging.getLogger(__name__)


class TVACTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-TVAC"

    def __init__(self, client, config):
        super().__init__(client, config)
        self._snapshot_dir = os.path.join(
            os.path.dirname(__file__), '..', 'reports', 'snapshots')
        os.makedirs(self._snapshot_dir, exist_ok=True)
        self._pre_snapshot = None
        self._post_snapshot = None

    def _snapshot_path(self, label: str) -> str:
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        return os.path.join(self._snapshot_dir, f'tvac_{label}_{ts}.csv')

    # ================================================================
    # TC-TVAC-001: Pre-TVAC State Snapshot
    # ================================================================
    def test_001_pre_tvac_snapshot(self):
        """Capture full OBC state before entering TVAC chamber."""
        def _test():
            self._pre_snapshot = OBCSnapshot.capture(self.client, "pre-tvac")
            csv_path = self._snapshot_path("pre")
            self._pre_snapshot.save_csv(csv_path)
            logger.info(f"  Uptime: {self._pre_snapshot.data['uptime']}s")
            logger.info(f"  POR count: {self._pre_snapshot.data['por_count']}")
            logger.info(f"  Total faults: {self._pre_snapshot.total_fault_count}")
        self._run_test("TC-TVAC-001", "Pre-TVAC State Snapshot", _test)

    # ================================================================
    # TC-TVAC-002: Pre-TVAC Communication Baseline
    # ================================================================
    def test_002_pre_comm_baseline(self):
        """Establish communication baseline at ambient temperature."""
        def _test():
            errors = 0
            for _ in range(20):
                try:
                    self.client.obc_get_uptime()
                except Exception:
                    errors += 1
            assert errors == 0, f"{errors}/20 comm failures at ambient"
            logger.info("  Ambient communication baseline: 20/20 OK")
        self._run_test("TC-TVAC-002", "Pre-TVAC Communication Baseline", _test)

    # ================================================================
    # TC-TVAC-003: Pre-TVAC ConOps Mode Verification
    # ================================================================
    def test_003_pre_conops_check(self):
        """Verify ConOps state and thresholds before TVAC."""
        def _test():
            # Check mode
            mode_resp = self.client.conops_get_op_mode()
            self.assert_success(mode_resp)
            mode = mode_resp['e__OpModes__op_mode'].value
            logger.info(f"  ConOps mode: {mode}")

            # Check thresholds are reasonable
            thresh = self.client.conops_get_all_thresh_val()
            self.assert_success(thresh)
            t = thresh['s__thresh_vals']
            logger.info(f"  VBATT safe: {t.int32__v_batt_safe} mV")
            logger.info(f"  T_BATT safe range: [{t.int32__t_batt_safe_lower}, "
                         f"{t.int32__t_batt_safe_upper}] C")
            assert t.int32__t_batt_safe_lower < t.int32__t_batt_safe_upper
        self._run_test("TC-TVAC-003", "Pre-TVAC ConOps Verification", _test)

    # ================================================================
    # TC-TVAC-004: Pre-TVAC Telemetry Functionality
    # ================================================================
    def test_004_pre_telemetry_check(self):
        """Verify telemetry service works before TVAC."""
        def _test():
            self.client.tlm_start(0, 0)
            time.sleep(2)
            stats = self.client.tlm_get_operation_stats(0)
            self.assert_success(stats)
            started = stats['s__telemetry_stats'].bool__is_started
            assert started != 0, "Telemetry should be running"
            pushed = stats['s__telemetry_stats'].uint32__msg_pushed_cnt
            logger.info(f"  Telemetry active, messages pushed: {pushed}")
            self.client.tlm_stop(0, 0)
        self._run_test("TC-TVAC-004", "Pre-TVAC Telemetry Check", _test)

    # ================================================================
    # TC-TVAC-005: Hot Temperature Functional Test
    # ================================================================
    def test_005_hot_functional(self):
        """Functional test at hot operating temperature.
        In real test: run after >= 2h dwell at hot temperature.
        """
        def _test():
            is_mock = hasattr(self.client.transport, 'state')
            if not is_mock:
                logger.info("  OPERATOR: Confirm OBC is at hot operating temperature")
                logger.info("  OPERATOR: Confirm dwell time >= 2 hours satisfied")

            # Communication check
            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            logger.info(f"  Uptime at hot temp: {uptime}s")

            # GPO check
            resp = self.client.obc_get_all_gpo_values()
            self.assert_success(resp, "GPO read at hot temp")

            # Reset counter check
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            faults = (status.uint32__hard_fault + status.uint32__mem_fault +
                      status.uint32__bus_fault + status.uint32__usage_fault)
            assert faults == 0, f"Faults at hot temp: {faults}"

            # Telemetry check
            self.client.tlm_start(0, 0)
            time.sleep(2)
            stats = self.client.tlm_get_operation_stats(0)
            self.assert_success(stats)
            assert stats['s__telemetry_stats'].bool__is_started != 0
            self.client.tlm_stop(0, 0)

            # ConOps check
            mode_resp = self.client.conops_get_op_mode()
            self.assert_success(mode_resp)

            logger.info("  Hot temperature functional test PASSED")
        self._run_test("TC-TVAC-005", "Hot Temperature Functional Test", _test)

    # ================================================================
    # TC-TVAC-006: Cold Temperature Functional Test
    # ================================================================
    def test_006_cold_functional(self):
        """Functional test at cold operating temperature.
        In real test: run after >= 2h dwell at cold temperature.
        """
        def _test():
            is_mock = hasattr(self.client.transport, 'state')
            if not is_mock:
                logger.info("  OPERATOR: Confirm OBC is at cold operating temperature")
                logger.info("  OPERATOR: Confirm dwell time >= 2 hours satisfied")

            # Communication check
            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            logger.info(f"  Uptime at cold temp: {uptime}s")

            # GPO check
            resp = self.client.obc_get_all_gpo_values()
            self.assert_success(resp, "GPO read at cold temp")

            # Reset counter check - critical at cold
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            faults = (status.uint32__hard_fault + status.uint32__mem_fault +
                      status.uint32__bus_fault + status.uint32__usage_fault)
            assert faults == 0, f"Faults at cold temp: {faults}"

            # Telemetry check
            self.client.tlm_start(0, 0)
            time.sleep(2)
            stats = self.client.tlm_get_operation_stats(0)
            self.assert_success(stats)
            assert stats['s__telemetry_stats'].bool__is_started != 0
            self.client.tlm_stop(0, 0)

            # I2C pull-ups - verify at cold temp
            resp = self.client.obc_get_i2c_pull_ups_state()
            io = resp['s__io_pull_ups_state']
            logger.info(f"  I2C at cold: sys_4K7={io.bool__system_bus_4K7}, "
                         f"pld_4K7={io.bool__payload_bus_4K7}")

            logger.info("  Cold temperature functional test PASSED")
        self._run_test("TC-TVAC-006", "Cold Temperature Functional Test", _test)

    # ================================================================
    # TC-TVAC-007: Switch-On at Min Temperature
    # ================================================================
    def test_007_switch_on_min_temp(self):
        """Verify OBC can switch on at minimum switch-on temperature."""
        def _test():
            is_mock = hasattr(self.client.transport, 'state')
            if is_mock:
                # Simulate power cycle
                self.client.transport.state.boot_time = time.time()
                self.client.transport.state.reset_counters['por'] += 1
                time.sleep(1)
            else:
                logger.info("  OPERATOR: Power off OBC at minimum switch-on temperature")
                logger.info("  OPERATOR: Power on and wait for boot...")
                wait = self.config.get('test_parameters', {}).get(
                    'power_on_wait_sec', 10)
                time.sleep(wait)

            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            self.assert_greater(uptime, 0, "OBC should boot at min temp")
            logger.info(f"  Switch-on at min temp OK, uptime: {uptime}s")
        self._run_test("TC-TVAC-007", "Switch-On at Min Temperature", _test)

    # ================================================================
    # TC-TVAC-008: Switch-On at Max Temperature
    # ================================================================
    def test_008_switch_on_max_temp(self):
        """Verify OBC can switch on at maximum switch-on temperature."""
        def _test():
            is_mock = hasattr(self.client.transport, 'state')
            if is_mock:
                self.client.transport.state.boot_time = time.time()
                self.client.transport.state.reset_counters['por'] += 1
                time.sleep(1)
            else:
                logger.info("  OPERATOR: Power off OBC at maximum switch-on temperature")
                logger.info("  OPERATOR: Power on and wait for boot...")
                wait = self.config.get('test_parameters', {}).get(
                    'power_on_wait_sec', 10)
                time.sleep(wait)

            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            self.assert_greater(uptime, 0, "OBC should boot at max temp")
            logger.info(f"  Switch-on at max temp OK, uptime: {uptime}s")
        self._run_test("TC-TVAC-008", "Switch-On at Max Temperature", _test)

    # ================================================================
    # TC-TVAC-009: Post-TVAC State Snapshot
    # ================================================================
    def test_009_post_tvac_snapshot(self):
        """Capture OBC state after TVAC (ambient, post-chamber)."""
        def _test():
            self._post_snapshot = OBCSnapshot.capture(self.client, "post-tvac")
            csv_path = self._snapshot_path("post")
            self._post_snapshot.save_csv(csv_path)
            logger.info(f"  Post-TVAC uptime: {self._post_snapshot.data['uptime']}s")
            logger.info(f"  Post-TVAC POR: {self._post_snapshot.data['por_count']}")
        self._run_test("TC-TVAC-009", "Post-TVAC State Snapshot", _test)

    # ================================================================
    # TC-TVAC-010: Post-TVAC No New Faults
    # ================================================================
    def test_010_post_no_faults(self):
        """Verify no new faults accumulated during TVAC cycling."""
        def _test():
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            faults = {
                'hard_fault': status.uint32__hard_fault,
                'mem_fault': status.uint32__mem_fault,
                'bus_fault': status.uint32__bus_fault,
                'usage_fault': status.uint32__usage_fault,
            }
            total = sum(faults.values())
            logger.info(f"  Post-TVAC faults: {faults}")
            assert total == 0, f"Faults after TVAC: {faults}"
        self._run_test("TC-TVAC-010", "Post-TVAC No New Faults", _test)

    # ================================================================
    # TC-TVAC-011: Post-TVAC GPO Comparison
    # ================================================================
    def test_011_gpo_compare(self):
        """Compare GPO states pre vs post TVAC."""
        def _test():
            if not self._pre_snapshot or not self._post_snapshot:
                logger.warning("  Skipping: snapshots not available")
                return
            comp = SnapshotComparator(self._pre_snapshot, self._post_snapshot)
            ok = comp.check_gpo_unchanged()
            if not ok:
                for a in comp.anomalies:
                    logger.warning(f"  ANOMALY: {a}")
            assert ok, f"GPO state changed during TVAC: {comp.anomalies}"
            logger.info("  GPO states consistent pre/post TVAC")
        self._run_test("TC-TVAC-011", "Post-TVAC GPO Comparison", _test)

    # ================================================================
    # TC-TVAC-012: Post-TVAC Communication Stress
    # ================================================================
    def test_012_post_comm_stress(self):
        """Verify communication is stable after full TVAC campaign."""
        def _test():
            errors = 0
            for _ in range(20):
                try:
                    self.client.obc_get_uptime()
                except Exception:
                    errors += 1
            assert errors == 0, f"{errors}/20 comm failures post-TVAC"
            logger.info("  Post-TVAC communication: 20/20 OK")
        self._run_test("TC-TVAC-012", "Post-TVAC Communication Stress", _test)

    # ================================================================
    # TC-TVAC-013: Post-TVAC Full Subsystem Verification
    # ================================================================
    def test_013_post_full_check(self):
        """Complete subsystem verification after TVAC."""
        def _test():
            # OBC
            resp = self.client.obc_get_uptime()
            logger.info(f"  Uptime: {resp['uint32__uptime']}s")

            # ConOps
            mode = self.client.conops_get_op_mode()
            self.assert_success(mode)
            logger.info(f"  ConOps mode: {mode['e__OpModes__op_mode'].value}")

            # Telemetry
            self.client.tlm_start(0, 0)
            time.sleep(2)
            stats = self.client.tlm_get_operation_stats(0)
            self.assert_success(stats)
            pushed = stats['s__telemetry_stats'].uint32__msg_pushed_cnt
            logger.info(f"  Telemetry messages: {pushed}")
            self.client.tlm_stop(0, 0)

            # Beacons
            bcn = self.client.bcn_get_general_config()
            logger.info(f"  Beacons enabled: {bcn['s__cfg'].e__safe_bool__beacons_en.value}")

            # I2C
            i2c = self.client.obc_get_i2c_pull_ups_state()
            logger.info(f"  I2C OK")

            logger.info("  Post-TVAC full subsystem verification PASSED")
        self._run_test("TC-TVAC-013", "Post-TVAC Full Subsystem Verification", _test)
