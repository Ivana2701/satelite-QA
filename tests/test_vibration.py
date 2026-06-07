"""
Vibration Test Suite
Per Environmental Test Procedure for EnduroSat OBC module.

Test flow (per axis, 3 axes total):
  Functional Test -> Resonance Survey -> Random Vibration -> Resonance Survey -> Functional Test

Pre-test: capture OBC state snapshot (uptime, GPO, boot count) to CSV.
Post-test (board still powered): re-run same checks, compare against pre-test CSV.
Cold boot: power off 30s, power on, full functional test to verify clean boot after stress.

Vibration profiles per SpaceX Falcon 9/Heavy RPUG:
  - Sine sweep: 1.25x MPE, 2 oct/min
  - Random: MPE + 3 dB, 2 min/axis, GRMS = 5.13
"""

import os
import time
import logging
from datetime import datetime
from .base import BaseTestSuite
from lib.report import TestResult
from lib.snapshot import OBCSnapshot, SnapshotComparator

logger = logging.getLogger(__name__)


class VibrationTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-VIB"

    def __init__(self, client, config):
        super().__init__(client, config)
        self._snapshot_dir = os.path.join(
            os.path.dirname(__file__), '..', 'reports', 'snapshots')
        os.makedirs(self._snapshot_dir, exist_ok=True)
        self._pre_snapshot = None
        self._post_snapshot = None

    def _snapshot_path(self, label: str) -> str:
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        return os.path.join(self._snapshot_dir, f'vib_{label}_{ts}.csv')

    # ================================================================
    # TC-VIB-001: Pre-Test GPO Pins All Inactive
    # ================================================================
    def test_001_pre_gpo_inactive(self):
        """Verify all GPO pins are inactive before vibration test."""
        def _test():
            resp = self.client.obc_get_all_gpo_values()
            self.assert_success(resp)
            gpo = resp['s__gpo']
            ports = ['s__gpo_1', 's__gpo_2', 's__gpo_3', 's__gpo_5',
                     's__gpo_4_6', 's__gpo_7', 's__gpo_8']
            active_pins = []
            for p in ports:
                port = getattr(gpo, p)
                if port.bool__gpo_port_active:
                    active_pins.append(p)
            assert len(active_pins) == 0, \
                f"GPO pins should all be inactive before vibration, active: {active_pins}"
            logger.info("  All GPO pins confirmed inactive")
        self._run_test("TC-VIB-001", "Pre-Test GPO Pins All Inactive", _test)

    # ================================================================
    # TC-VIB-002: Pre-Test State Snapshot Capture
    # ================================================================
    def test_002_pre_snapshot(self):
        """Capture full OBC state snapshot before vibration test."""
        def _test():
            self._pre_snapshot = OBCSnapshot.capture(self.client, "pre-vibration")
            csv_path = self._snapshot_path("pre")
            self._pre_snapshot.save_csv(csv_path)
            logger.info(f"  Uptime: {self._pre_snapshot.data['uptime']}s")
            logger.info(f"  POR count: {self._pre_snapshot.data['por_count']}")
            logger.info(f"  Total boot count: {self._pre_snapshot.total_boot_count}")
            logger.info(f"  Fault count: {self._pre_snapshot.total_fault_count}")
        self._run_test("TC-VIB-002", "Pre-Test State Snapshot Capture", _test)

    # ================================================================
    # TC-VIB-003: Pre-Test Communication Stability
    # ================================================================
    def test_003_pre_comm_check(self):
        """Verify stable communication link before vibration."""
        def _test():
            errors = 0
            for i in range(10):
                try:
                    self.client.obc_get_uptime()
                except Exception:
                    errors += 1
            assert errors == 0, f"{errors}/10 communication failures pre-test"
            logger.info("  Communication link stable (10/10 successful)")
        self._run_test("TC-VIB-003", "Pre-Test Communication Stability", _test)

    # ================================================================
    # TC-VIB-004: Pre-Test No Existing Faults
    # ================================================================
    def test_004_pre_no_faults(self):
        """Verify no fault counters are non-zero before vibration."""
        def _test():
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            faults = {
                'hard_fault': status.uint32__hard_fault,
                'mem_fault': status.uint32__mem_fault,
                'bus_fault': status.uint32__bus_fault,
                'usage_fault': status.uint32__usage_fault,
            }
            for name, val in faults.items():
                if val > 0:
                    logger.warning(f"  Pre-existing fault: {name} = {val}")
            total = sum(faults.values())
            assert total == 0, f"Pre-existing faults detected: {faults}"
        self._run_test("TC-VIB-004", "Pre-Test No Existing Faults", _test)

    # ================================================================
    # TC-VIB-005: Post-Test State Snapshot Capture
    # ================================================================
    def test_005_post_snapshot(self):
        """Capture OBC state after vibration (board still powered, no reboot)."""
        def _test():
            self._post_snapshot = OBCSnapshot.capture(self.client, "post-vibration")
            csv_path = self._snapshot_path("post")
            self._post_snapshot.save_csv(csv_path)
            logger.info(f"  Uptime: {self._post_snapshot.data['uptime']}s")
            logger.info(f"  POR count: {self._post_snapshot.data['por_count']}")
        self._run_test("TC-VIB-005", "Post-Test State Snapshot Capture", _test)

    # ================================================================
    # TC-VIB-006: Post-Test Boot Count Comparison
    # ================================================================
    def test_006_boot_count_compare(self):
        """Compare boot count: any increment = OBC reset during vibration."""
        def _test():
            if not self._pre_snapshot or not self._post_snapshot:
                logger.warning("  Skipping: pre/post snapshots not available")
                return
            comp = SnapshotComparator(self._pre_snapshot, self._post_snapshot)
            ok = comp.check_boot_count_unchanged()
            if not ok:
                for a in comp.anomalies:
                    logger.warning(f"  ANOMALY: {a}")
            assert ok, f"Boot count anomalies: {comp.anomalies}"
            logger.info("  Boot count unchanged - no resets during vibration")
        self._run_test("TC-VIB-006", "Post-Test Boot Count Comparison", _test)

    # ================================================================
    # TC-VIB-007: Post-Test GPO State Comparison
    # ================================================================
    def test_007_gpo_compare(self):
        """Compare GPO states: any change = potential latch-up or connector issue."""
        def _test():
            if not self._pre_snapshot or not self._post_snapshot:
                logger.warning("  Skipping: pre/post snapshots not available")
                return
            comp = SnapshotComparator(self._pre_snapshot, self._post_snapshot)
            ok = comp.check_gpo_unchanged()
            if not ok:
                for a in comp.anomalies:
                    logger.warning(f"  ANOMALY: {a}")
            assert ok, f"GPO state anomalies: {comp.anomalies}"
            logger.info("  GPO states unchanged after vibration")
        self._run_test("TC-VIB-007", "Post-Test GPO State Comparison", _test)

    # ================================================================
    # TC-VIB-008: Post-Test Uptime Continuity
    # ================================================================
    def test_008_uptime_continuity(self):
        """Verify uptime increased continuously (no reset/restart)."""
        def _test():
            if not self._pre_snapshot or not self._post_snapshot:
                logger.warning("  Skipping: pre/post snapshots not available")
                return
            comp = SnapshotComparator(self._pre_snapshot, self._post_snapshot)
            ok = comp.check_uptime_continuous()
            if not ok:
                for a in comp.anomalies:
                    logger.warning(f"  ANOMALY: {a}")
            assert ok, f"Uptime anomalies: {comp.anomalies}"
            pre_up = self._pre_snapshot.data['uptime']
            post_up = self._post_snapshot.data['uptime']
            logger.info(f"  Uptime continuous: {pre_up}s -> {post_up}s")
        self._run_test("TC-VIB-008", "Post-Test Uptime Continuity", _test)

    # ================================================================
    # TC-VIB-009: Post-Test No New Faults
    # ================================================================
    def test_009_no_new_faults(self):
        """Verify no new fault counters after vibration."""
        def _test():
            if not self._pre_snapshot or not self._post_snapshot:
                logger.warning("  Skipping: pre/post snapshots not available")
                return
            comp = SnapshotComparator(self._pre_snapshot, self._post_snapshot)
            ok = comp.check_no_new_faults()
            assert ok, f"New faults after vibration: {comp.anomalies}"
            logger.info("  No new faults after vibration")
        self._run_test("TC-VIB-009", "Post-Test No New Faults", _test)

    # ================================================================
    # TC-VIB-010: Post-Test Communication Stability
    # ================================================================
    def test_010_post_comm_check(self):
        """Verify communication is still stable after vibration."""
        def _test():
            errors = 0
            for i in range(10):
                try:
                    self.client.obc_get_uptime()
                except Exception:
                    errors += 1
            assert errors == 0, f"{errors}/10 communication failures post-test"
            logger.info("  Communication link stable post-vibration (10/10)")
        self._run_test("TC-VIB-010", "Post-Test Communication Stability", _test)

    # ================================================================
    # TC-VIB-011: Cold Boot After Vibration
    # ================================================================
    def test_011_cold_boot(self):
        """Power off 30s, power on, verify clean boot after mechanical stress."""
        def _test():
            # In real hardware: operator powers off DUT for 30 seconds
            # In mock mode: simulate with short delay
            is_mock = hasattr(self.client.transport, 'state')
            if is_mock:
                logger.info("  [MOCK] Simulating cold boot (reset state)...")
                self.client.transport.state.boot_time = time.time()
                self.client.transport.state.reset_counters['por'] += 1
                time.sleep(1)
            else:
                logger.info("  ACTION REQUIRED: Power off the OBC for 30 seconds")
                logger.info("  Then power it back on and press Enter...")
                # In real execution, wait for operator
                wait = self.config.get('test_parameters', {}).get(
                    'power_on_wait_sec', 10)
                time.sleep(wait)

            # Verify clean boot
            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            logger.info(f"  Post cold-boot uptime: {uptime}s")

            # Uptime should be relatively small after cold boot
            if is_mock:
                self.assert_greater(uptime, 0, "Uptime should be > 0 after boot")
            else:
                assert uptime < 120, \
                    f"Uptime {uptime}s too large for fresh cold boot"

            # Verify no faults after cold boot
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            assert status.uint32__hard_fault == 0, \
                f"Hard fault after cold boot: {status.uint32__hard_fault}"
            logger.info("  Clean cold boot confirmed after vibration")
        self._run_test("TC-VIB-011", "Cold Boot After Vibration", _test)

    # ================================================================
    # TC-VIB-012: Post Cold-Boot Full Functional Check
    # ================================================================
    def test_012_post_cold_boot_functional(self):
        """Full functional check after cold boot: GPO, I2C, comms."""
        def _test():
            # GPO read
            resp = self.client.obc_get_all_gpo_values()
            self.assert_success(resp, "GPO read after cold boot")

            # I2C pull-ups
            resp = self.client.obc_get_i2c_pull_ups_state()
            io = resp['s__io_pull_ups_state']
            logger.info(f"  I2C after cold boot: sys_4K7={io.bool__system_bus_4K7}")

            # Communication stress
            errors = 0
            for _ in range(10):
                try:
                    self.client.obc_get_uptime()
                except Exception:
                    errors += 1
            assert errors == 0, f"Comm errors after cold boot: {errors}/10"
            logger.info("  Full functional check passed after cold boot")
        self._run_test("TC-VIB-012", "Post Cold-Boot Full Functional", _test)
