"""
OBC (Onboard Computer) Test Suite
Tests: uptime, reset counters, GPO ports, I2C pull-ups, MAC addresses.
"""

import time
import logging
from .base import BaseTestSuite
from lib.report import TestResult

logger = logging.getLogger(__name__)


class OBCTestSuite(BaseTestSuite):
    SUITE_PREFIX = "TC-OBC"

    # ================================================================
    # TC-OBC-001: OBC Uptime Verification
    # ================================================================
    def test_001_uptime(self):
        """Verify OBC reports a valid uptime value after boot."""
        def _test():
            resp = self.client.obc_get_uptime()
            uptime = resp['uint32__uptime']
            self.assert_greater(uptime, 0, "Uptime must be > 0 after boot")
            logger.info(f"  Uptime: {uptime} seconds")
        self._run_test("TC-OBC-001", "OBC Uptime Verification", _test)

    # ================================================================
    # TC-OBC-002: Uptime Monotonicity Check
    # ================================================================
    def test_002_uptime_monotonic(self):
        """Verify uptime increases over time."""
        def _test():
            resp1 = self.client.obc_get_uptime()
            t1 = resp1['uint32__uptime']
            time.sleep(3)
            resp2 = self.client.obc_get_uptime()
            t2 = resp2['uint32__uptime']
            tolerance = self.config.get('test_parameters', {}).get('uptime_tolerance_sec', 5)
            self.assert_greater(t2, t1, "Uptime must increase over time")
            diff = t2 - t1
            self.assert_in_range(diff, 2, 3 + tolerance,
                                 f"Expected ~3s difference, got {diff}s")
        self._run_test("TC-OBC-002", "Uptime Monotonicity Check", _test)

    # ================================================================
    # TC-OBC-003: Reset Counters Read
    # ================================================================
    def test_003_reset_counters_read(self):
        """Verify reset counters can be read without error."""
        def _test():
            resp = self.client.obc_get_reset_counters()
            status = resp['s__status']
            # Verify all counter fields are present and non-negative
            counters = {
                'wwd': status.uint32__wwd,
                'iwd': status.uint32__iwd,
                'lpr': status.uint32__lpr,
                'por': status.uint32__por,
                'rst_pin': status.uint32__rst_pin,
                'bor': status.uint32__bor,
                'hard_fault': status.uint32__hard_fault,
                'mem_fault': status.uint32__mem_fault,
                'bus_fault': status.uint32__bus_fault,
                'usage_fault': status.uint32__usage_fault,
            }
            for name, val in counters.items():
                assert val >= 0, f"Counter {name} has invalid value: {val}"
            logger.info(f"  Reset counters: {counters}")
        self._run_test("TC-OBC-003", "Reset Counters Read", _test)

    # ================================================================
    # TC-OBC-004: Clear All Reset Counters
    # ================================================================
    def test_004_clear_reset_counters(self):
        """Verify clearing all reset counters works and counters become 0."""
        def _test():
            # ResetCntrId.ALL = 10
            resp = self.client.obc_clear_reset_counter(10)
            self.assert_success(resp, "Clear all reset counters")
            # Read back and verify most are 0 (POR may have incremented)
            resp2 = self.client.obc_get_reset_counters()
            status = resp2['s__status']
            assert status.uint32__hard_fault == 0, "hard_fault should be 0 after clear"
            assert status.uint32__mem_fault == 0, "mem_fault should be 0 after clear"
            assert status.uint32__bus_fault == 0, "bus_fault should be 0 after clear"
            assert status.uint32__usage_fault == 0, "usage_fault should be 0 after clear"
        self._run_test("TC-OBC-004", "Clear All Reset Counters", _test)

    # ================================================================
    # TC-OBC-005: GPO Ports Read
    # ================================================================
    def test_005_gpo_read(self):
        """Verify all GPO port values can be read."""
        def _test():
            resp = self.client.obc_get_all_gpo_values()
            self.assert_success(resp, "Get all GPO values")
            gpo = resp['s__gpo']
            # Verify all port structs exist
            ports = ['s__gpo_1', 's__gpo_2', 's__gpo_3', 's__gpo_5',
                     's__gpo_4_6', 's__gpo_7', 's__gpo_8']
            for port_name in ports:
                port = getattr(gpo, port_name)
                assert port is not None, f"GPO port {port_name} is None"
            logger.info("  All GPO ports read successfully")
        self._run_test("TC-OBC-005", "GPO Ports Read", _test)

    # ================================================================
    # TC-OBC-006: GPO Port Set and Verify
    # ================================================================
    def test_006_gpo_set_verify(self):
        """Set a GPO port and verify the change persists."""
        def _test():
            # First read current state
            orig = self.client.obc_get_all_gpo_values()
            self.assert_success(orig, "Read original GPO")

            # Build a set struct - we access the API types through the client
            api = self.client.obc_api
            OBC = type(api)

            # Create set struct with DONT_TOUCH for all except GPO_1
            dont_touch = OBC.struct_GpoSetPortsType(
                e__GpoSetTypes__gpo_port_nvm=OBC.enum_GpoSetTypes.GPOSETTYPES_DONT_TOUCH,
                e__GpoSetTypes__gpo_port_active=OBC.enum_GpoSetTypes.GPOSETTYPES_DONT_TOUCH,
            )
            set_gpo1 = OBC.struct_GpoSetPortsType(
                e__GpoSetTypes__gpo_port_nvm=OBC.enum_GpoSetTypes.GPOSETTYPES_DONT_TOUCH,
                e__GpoSetTypes__gpo_port_active=OBC.enum_GpoSetTypes.GPOSETTYPES_SET,
            )
            gpo_set = OBC.struct_GpoPortsSetStruct(
                s__gpo_1=set_gpo1,
                s__gpo_2=dont_touch, s__gpo_3=dont_touch,
                s__gpo_5=dont_touch, s__gpo_4_6=dont_touch,
                s__gpo_7=dont_touch, s__gpo_8=dont_touch,
            )
            resp = self.client.obc_set_all_gpo_values(gpo_set)
            self.assert_success(resp, "Set GPO_1 active")

            # Read back and verify GPO_1 active is set
            verify = self.client.obc_get_all_gpo_values()
            self.assert_success(verify, "Verify GPO after set")
            gpo1_active = verify['s__gpo'].s__gpo_1.bool__gpo_port_active
            assert gpo1_active != 0, "GPO_1 active should be SET"

            # Restore: reset GPO_1
            reset_gpo1 = OBC.struct_GpoSetPortsType(
                e__GpoSetTypes__gpo_port_nvm=OBC.enum_GpoSetTypes.GPOSETTYPES_DONT_TOUCH,
                e__GpoSetTypes__gpo_port_active=OBC.enum_GpoSetTypes.GPOSETTYPES_RESET,
            )
            gpo_restore = OBC.struct_GpoPortsSetStruct(
                s__gpo_1=reset_gpo1,
                s__gpo_2=dont_touch, s__gpo_3=dont_touch,
                s__gpo_5=dont_touch, s__gpo_4_6=dont_touch,
                s__gpo_7=dont_touch, s__gpo_8=dont_touch,
            )
            self.client.obc_set_all_gpo_values(gpo_restore)
        self._run_test("TC-OBC-006", "GPO Port Set and Verify", _test)

    # ================================================================
    # TC-OBC-007: I2C Pull-Ups State Read
    # ================================================================
    def test_007_i2c_pull_ups_read(self):
        """Verify I2C pull-up resistor states can be read."""
        def _test():
            resp = self.client.obc_get_i2c_pull_ups_state()
            nvm = resp['s__nvm_pull_ups_state']
            io = resp['s__io_pull_ups_state']
            logger.info(f"  NVM pull-ups: sys_4K7={nvm.bool__system_bus_4K7}, "
                        f"sys_10K={nvm.bool__system_bus_10K}, "
                        f"pld_4K7={nvm.bool__payload_bus_4K7}, "
                        f"pld_10K={nvm.bool__payload_bus_10K}")
            logger.info(f"  IO pull-ups:  sys_4K7={io.bool__system_bus_4K7}, "
                        f"sys_10K={io.bool__system_bus_10K}, "
                        f"pld_4K7={io.bool__payload_bus_4K7}, "
                        f"pld_10K={io.bool__payload_bus_10K}")
        self._run_test("TC-OBC-007", "I2C Pull-Ups State Read", _test)

    # ================================================================
    # TC-OBC-008: I2C Pull-Ups Set and Verify
    # ================================================================
    def test_008_i2c_pull_ups_set(self):
        """Set I2C pull-up configuration and verify."""
        def _test():
            # Read original
            orig = self.client.obc_get_i2c_pull_ups_state()
            orig_nvm = orig['s__nvm_pull_ups_state']

            api = self.client.obc_api
            OBC = type(api)

            # Set all pull-ups enabled
            new_state = OBC.struct_I2CPullUpsState(
                bool__system_bus_4K7=1,
                bool__system_bus_10K=0,
                bool__payload_bus_4K7=1,
                bool__payload_bus_10K=0,
            )
            resp = self.client.obc_set_i2c_pull_ups_state(new_state)
            io_state = resp['s__pull_ups_io_state']
            assert io_state.bool__system_bus_4K7 == 1, "System 4K7 should be enabled"
            assert io_state.bool__payload_bus_4K7 == 1, "Payload 4K7 should be enabled"

            # Restore original
            restore = OBC.struct_I2CPullUpsState(
                bool__system_bus_4K7=orig_nvm.bool__system_bus_4K7,
                bool__system_bus_10K=orig_nvm.bool__system_bus_10K,
                bool__payload_bus_4K7=orig_nvm.bool__payload_bus_4K7,
                bool__payload_bus_10K=orig_nvm.bool__payload_bus_10K,
            )
            self.client.obc_set_i2c_pull_ups_state(restore)
        self._run_test("TC-OBC-008", "I2C Pull-Ups Set and Verify", _test)

    # ================================================================
    # TC-OBC-009: MAC Address Read
    # ================================================================
    def test_009_mac_address_read(self):
        """Read the OBC MAC address for device ID 0."""
        def _test():
            resp = self.client.obc_get_device_mac_address(0)
            self.assert_success(resp, "Get device MAC address")
            mac = resp['uint8__mac_address']
            logger.info(f"  Device 0 MAC address: {mac}")
            assert 0 <= mac <= 255, f"MAC address out of range: {mac}"
        self._run_test("TC-OBC-009", "MAC Address Read", _test)

    # ================================================================
    # TC-OBC-010: No Fault Counters After Boot
    # ================================================================
    def test_010_no_faults_after_boot(self):
        """Verify no hard/mem/bus/usage faults since last counter clear."""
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
                    logger.warning(f"  Fault counter {name} = {val}")
            # This is informational - log but may still pass depending on context
            total_faults = sum(faults.values())
            assert total_faults == 0, f"Fault counters are non-zero: {faults}"
        self._run_test("TC-OBC-010", "No Fault Counters After Boot", _test)
