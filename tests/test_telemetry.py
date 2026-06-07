"""
Telemetry Service Test Suite
Tests: start/stop, presets, configuration, operation stats, file sink.
"""

import time
import logging
from .base import BaseTestSuite
from lib.report import TestResult

logger = logging.getLogger(__name__)


class TelemetryTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-TLM"

    # TelemetryInstance enum
    TLM_INST_0 = 0
    TLM_INST_1 = 1

    # ================================================================
    # TC-TLM-001: Read Telemetry General Config
    # ================================================================
    def test_001_read_general_config(self):
        """Read the telemetry general configuration."""
        def _test():
            resp = self.client.tlm_get_general_config(self.TLM_INST_0)
            self.assert_success(resp)
            cfg = resp['s__cfg']
            auto_start = cfg.bool__tlm_auto_start_en
            logger.info(f"  TLM_INST_0 auto_start_en: {auto_start}")
        self._run_test("TC-TLM-001", "Read Telemetry General Config", _test)

    # ================================================================
    # TC-TLM-002: Start and Stop Telemetry
    # ================================================================
    def test_002_start_stop(self):
        """Start telemetry, verify it's running, then stop."""
        def _test():
            # Start with no auto-stop (hold_time=0)
            resp = self.client.tlm_start(self.TLM_INST_0, 0)
            self.assert_success(resp, "Start telemetry")

            # Verify stats show it's started
            time.sleep(2)
            stats = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            self.assert_success(stats)
            tlm_stats = stats['s__telemetry_stats']
            assert tlm_stats.bool__is_started != 0, "Telemetry should be started"
            logger.info(f"  Messages pushed: {tlm_stats.uint32__msg_pushed_cnt}")

            # Stop
            resp = self.client.tlm_stop(self.TLM_INST_0, 0)
            self.assert_success(resp, "Stop telemetry")

            time.sleep(1)
            stats2 = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            self.assert_success(stats2)
            assert stats2['s__telemetry_stats'].bool__is_started == 0, \
                "Telemetry should be stopped"
        self._run_test("TC-TLM-002", "Start and Stop Telemetry", _test)

    # ================================================================
    # TC-TLM-003: Telemetry with Hold Time
    # ================================================================
    def test_003_start_with_hold_time(self):
        """Start telemetry with auto-stop after hold_time seconds."""
        def _test():
            hold_time = 5
            resp = self.client.tlm_start(self.TLM_INST_0, hold_time)
            self.assert_success(resp, "Start telemetry with hold time")

            # Should be running
            time.sleep(1)
            stats = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            assert stats['s__telemetry_stats'].bool__is_started != 0

            # Wait for auto-stop
            logger.info(f"  Waiting {hold_time + 2}s for auto-stop...")
            time.sleep(hold_time + 2)

            stats2 = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            self.assert_success(stats2)
            assert stats2['s__telemetry_stats'].bool__is_started == 0, \
                "Telemetry should auto-stop after hold time"
        self._run_test("TC-TLM-003", "Telemetry Auto-Stop Hold Time", _test)

    # ================================================================
    # TC-TLM-004: Message Collection Verification
    # ================================================================
    def test_004_message_collection(self):
        """Verify messages are collected during telemetry operation."""
        def _test():
            # Get initial stats
            stats0 = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            initial_count = stats0['s__telemetry_stats'].uint32__msg_pushed_cnt

            # Start telemetry
            self.client.tlm_start(self.TLM_INST_0, 0)
            collect_time = self.config.get('test_parameters', {}).get(
                'telemetry_collection_sec', 10)
            logger.info(f"  Collecting telemetry for {collect_time}s...")
            time.sleep(collect_time)

            # Check stats
            stats1 = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            new_count = stats1['s__telemetry_stats'].uint32__msg_pushed_cnt
            delta = new_count - initial_count
            logger.info(f"  Messages collected: {delta} (total: {new_count})")
            assert delta > 0, f"Expected new messages, got delta={delta}"

            self.client.tlm_stop(self.TLM_INST_0, 0)
        self._run_test("TC-TLM-004", "Message Collection Verification", _test)

    # ================================================================
    # TC-TLM-005: Active Preset Get/Set
    # ================================================================
    def test_005_active_preset(self):
        """Get and set the active telemetry preset."""
        def _test():
            # Read current
            resp = self.client.tlm_get_active_preset(self.TLM_INST_0)
            self.assert_success(resp)
            orig_preset = resp['uint8__active_preset_id']
            logger.info(f"  Current active preset: {orig_preset}")

            # Set preset 0
            resp = self.client.tlm_set_active_preset(self.TLM_INST_0, 0)
            self.assert_success(resp, "Set active preset to 0")

            # Verify
            verify = self.client.tlm_get_active_preset(self.TLM_INST_0)
            self.assert_success(verify)
            self.assert_equal(verify['uint8__active_preset_id'], 0)

            # Restore
            self.client.tlm_set_active_preset(self.TLM_INST_0, orig_preset)
        self._run_test("TC-TLM-005", "Active Preset Get/Set", _test)

    # ================================================================
    # TC-TLM-006: File Sink Configuration Read
    # ================================================================
    def test_006_file_sink_config(self):
        """Read the telemetry file sink configuration."""
        def _test():
            resp = self.client.tlm_get_file_sink_config(self.TLM_INST_0)
            self.assert_success(resp)
            size_cfg = resp['s__size_limit_cfg']
            logger.info(f"  File size limit: {size_cfg.uint32__size_limit_kb} KB")
            logger.info(f"  Max log files: {size_cfg.uint16__max_log_files_cnt}")
            assert size_cfg.uint32__size_limit_kb > 0, "Size limit should be > 0"
        self._run_test("TC-TLM-006", "File Sink Configuration Read", _test)

    # ================================================================
    # TC-TLM-007: No Discarded Messages
    # ================================================================
    def test_007_no_discarded_messages(self):
        """Verify no telemetry messages have been discarded."""
        def _test():
            stats = self.client.tlm_get_operation_stats(self.TLM_INST_0)
            self.assert_success(stats)
            discarded = stats['s__telemetry_stats'].uint32__discarded_messages_cnt
            logger.info(f"  Discarded messages: {discarded}")
            assert discarded == 0, f"Discarded messages = {discarded}, expected 0"
        self._run_test("TC-TLM-007", "No Discarded Messages", _test)
