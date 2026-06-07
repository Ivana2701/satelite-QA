"""
Beacons Service Test Suite
Tests: configuration read/write, presets, enable/disable.
"""

import logging
from .base import BaseTestSuite
from lib.report import TestResult

logger = logging.getLogger(__name__)


class BeaconsTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-BCN"

    # safe_bool values
    SAFE_FALSE = 0x00
    SAFE_TRUE = 0xFF

    # ================================================================
    # TC-BCN-001: Read Beacon General Configuration
    # ================================================================
    def test_001_read_general_config(self):
        """Read the beacon general configuration."""
        def _test():
            resp = self.client.bcn_get_general_config()
            cfg = resp['s__cfg']
            logger.info(f"  Beacons enabled: {cfg.e__safe_bool__beacons_en.value}")
            logger.info(f"  Chunk transfer: {cfg.e__safe_bool__chunk_based_transfer_en.value}")
            logger.info(f"  TX period: {cfg.uint32__bcn_tx_period} ms")
            logger.info(f"  Inter-frame period: {cfg.uint32__bcn_inter_frame_period} ms")
            assert cfg.uint32__bcn_tx_period > 0, "TX period must be > 0"
        self._run_test("TC-BCN-001", "Read Beacon General Config", _test)

    # ================================================================
    # TC-BCN-002: Set Beacon Configuration
    # ================================================================
    def test_002_set_general_config(self):
        """Modify beacon configuration and verify."""
        def _test():
            # Read original
            orig_resp = self.client.bcn_get_general_config()
            orig_cfg = orig_resp['s__cfg']

            api = self.client.beacons_api
            BCN = type(api)

            # Create modified config with different TX period
            new_tx_period = 30000  # 30 seconds
            new_cfg = BCN.struct_bcn_general_cfg(
                e__safe_bool__beacons_en=orig_cfg.e__safe_bool__beacons_en.value,
                e__safe_bool__chunk_based_transfer_en=orig_cfg.e__safe_bool__chunk_based_transfer_en.value,
                uint32__bcn_tx_period=new_tx_period,
                uint32__bcn_inter_frame_period=orig_cfg.uint32__bcn_inter_frame_period,
            )
            resp = self.client.bcn_set_general_config(new_cfg)
            self.assert_success(resp, "Set beacon config")

            # Verify
            verify = self.client.bcn_get_general_config()
            verify_cfg = verify['s__cfg']
            self.assert_equal(verify_cfg.uint32__bcn_tx_period, new_tx_period,
                              "TX period should match")

            # Restore original
            restore_cfg = BCN.struct_bcn_general_cfg(
                e__safe_bool__beacons_en=orig_cfg.e__safe_bool__beacons_en.value,
                e__safe_bool__chunk_based_transfer_en=orig_cfg.e__safe_bool__chunk_based_transfer_en.value,
                uint32__bcn_tx_period=orig_cfg.uint32__bcn_tx_period,
                uint32__bcn_inter_frame_period=orig_cfg.uint32__bcn_inter_frame_period,
            )
            self.client.bcn_set_general_config(restore_cfg)
        self._run_test("TC-BCN-002", "Set Beacon Configuration", _test)

    # ================================================================
    # TC-BCN-003: Active Preset Read
    # ================================================================
    def test_003_active_preset_read(self):
        """Read the currently active beacon preset."""
        def _test():
            resp = self.client.bcn_get_active_preset()
            preset_id = resp['uint8__active_preset_id']
            logger.info(f"  Active beacon preset: {preset_id}")
            assert 0 <= preset_id <= 255, f"Preset ID out of range: {preset_id}"
        self._run_test("TC-BCN-003", "Active Preset Read", _test)

    # ================================================================
    # TC-BCN-004: Set Active Preset
    # ================================================================
    def test_004_set_active_preset(self):
        """Set a different active preset and verify."""
        def _test():
            # Read original
            orig = self.client.bcn_get_active_preset()
            orig_preset = orig['uint8__active_preset_id']

            # Set preset 0
            resp = self.client.bcn_set_active_preset(0)
            self.assert_success(resp, "Set active preset to 0")

            # Verify
            verify = self.client.bcn_get_active_preset()
            self.assert_equal(verify['uint8__active_preset_id'], 0)

            # Restore
            self.client.bcn_set_active_preset(orig_preset)
        self._run_test("TC-BCN-004", "Set Active Preset", _test)

    # ================================================================
    # TC-BCN-005: Restore Active Preset
    # ================================================================
    def test_005_restore_preset(self):
        """Restore the active preset to autonomous mode (ConOps-managed)."""
        def _test():
            resp = self.client.bcn_restore_active_preset()
            self.assert_success(resp, "Restore active preset")
        self._run_test("TC-BCN-005", "Restore Active Preset", _test)

    # ================================================================
    # TC-BCN-006: Beacon Enable/Disable Cycle
    # ================================================================
    def test_006_enable_disable(self):
        """Disable and re-enable beacons, verifying state changes."""
        def _test():
            # Read original
            orig_resp = self.client.bcn_get_general_config()
            orig_cfg = orig_resp['s__cfg']

            api = self.client.beacons_api
            BCN = type(api)

            # Disable beacons
            disabled_cfg = BCN.struct_bcn_general_cfg(
                e__safe_bool__beacons_en=self.SAFE_FALSE,
                e__safe_bool__chunk_based_transfer_en=orig_cfg.e__safe_bool__chunk_based_transfer_en.value,
                uint32__bcn_tx_period=orig_cfg.uint32__bcn_tx_period,
                uint32__bcn_inter_frame_period=orig_cfg.uint32__bcn_inter_frame_period,
            )
            resp = self.client.bcn_set_general_config(disabled_cfg)
            self.assert_success(resp, "Disable beacons")

            # Verify disabled
            verify = self.client.bcn_get_general_config()
            self.assert_equal(verify['s__cfg'].e__safe_bool__beacons_en.value,
                              self.SAFE_FALSE, "Beacons should be disabled")

            # Re-enable
            enabled_cfg = BCN.struct_bcn_general_cfg(
                e__safe_bool__beacons_en=self.SAFE_TRUE,
                e__safe_bool__chunk_based_transfer_en=orig_cfg.e__safe_bool__chunk_based_transfer_en.value,
                uint32__bcn_tx_period=orig_cfg.uint32__bcn_tx_period,
                uint32__bcn_inter_frame_period=orig_cfg.uint32__bcn_inter_frame_period,
            )
            resp = self.client.bcn_set_general_config(enabled_cfg)
            self.assert_success(resp, "Re-enable beacons")

            # Restore original state
            restore_cfg = BCN.struct_bcn_general_cfg(
                e__safe_bool__beacons_en=orig_cfg.e__safe_bool__beacons_en.value,
                e__safe_bool__chunk_based_transfer_en=orig_cfg.e__safe_bool__chunk_based_transfer_en.value,
                uint32__bcn_tx_period=orig_cfg.uint32__bcn_tx_period,
                uint32__bcn_inter_frame_period=orig_cfg.uint32__bcn_inter_frame_period,
            )
            self.client.bcn_set_general_config(restore_cfg)
        self._run_test("TC-BCN-006", "Beacon Enable/Disable Cycle", _test)
