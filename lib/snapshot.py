"""
OBC state snapshot capture and comparison.
Used for pre/post environmental test verification per the Environmental Test Procedure.
Captures: uptime, GPO states, reset counters (boot count), I2C pull-ups.
Saves to timestamped CSV for traceability.
"""

import csv
import os
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


class OBCSnapshot:
    """Captures and stores a full OBC state snapshot."""

    FIELDS = [
        'timestamp', 'label',
        'uptime',
        'por_count', 'wwd_count', 'iwd_count', 'lpr_count',
        'rst_pin_count', 'bor_count',
        'hard_fault_count', 'mem_fault_count', 'bus_fault_count', 'usage_fault_count',
        'gpo_1_nvm', 'gpo_1_active',
        'gpo_2_nvm', 'gpo_2_active',
        'gpo_3_nvm', 'gpo_3_active',
        'gpo_5_nvm', 'gpo_5_active',
        'gpo_4_6_nvm', 'gpo_4_6_active',
        'gpo_7_nvm', 'gpo_7_active',
        'gpo_8_nvm', 'gpo_8_active',
        'i2c_sys_4k7', 'i2c_sys_10k', 'i2c_pld_4k7', 'i2c_pld_10k',
    ]

    def __init__(self):
        self.data = {}

    @staticmethod
    def capture(client, label: str = "") -> 'OBCSnapshot':
        """Capture a full OBC state snapshot from live hardware."""
        snap = OBCSnapshot()
        snap.data['timestamp'] = datetime.now().isoformat()
        snap.data['label'] = label

        # Uptime
        resp = client.obc_get_uptime()
        snap.data['uptime'] = resp['uint32__uptime']

        # Reset counters
        resp = client.obc_get_reset_counters()
        status = resp['s__status']
        snap.data['por_count'] = status.uint32__por
        snap.data['wwd_count'] = status.uint32__wwd
        snap.data['iwd_count'] = status.uint32__iwd
        snap.data['lpr_count'] = status.uint32__lpr
        snap.data['rst_pin_count'] = status.uint32__rst_pin
        snap.data['bor_count'] = status.uint32__bor
        snap.data['hard_fault_count'] = status.uint32__hard_fault
        snap.data['mem_fault_count'] = status.uint32__mem_fault
        snap.data['bus_fault_count'] = status.uint32__bus_fault
        snap.data['usage_fault_count'] = status.uint32__usage_fault

        # GPO states
        resp = client.obc_get_all_gpo_values()
        gpo = resp['s__gpo']
        port_names = ['s__gpo_1', 's__gpo_2', 's__gpo_3', 's__gpo_5',
                      's__gpo_4_6', 's__gpo_7', 's__gpo_8']
        csv_names = ['gpo_1', 'gpo_2', 'gpo_3', 'gpo_5',
                     'gpo_4_6', 'gpo_7', 'gpo_8']
        for port_attr, csv_name in zip(port_names, csv_names):
            port = getattr(gpo, port_attr)
            snap.data[f'{csv_name}_nvm'] = port.bool__gpo_port_nvm
            snap.data[f'{csv_name}_active'] = port.bool__gpo_port_active

        # I2C pull-ups
        resp = client.obc_get_i2c_pull_ups_state()
        io = resp['s__io_pull_ups_state']
        snap.data['i2c_sys_4k7'] = io.bool__system_bus_4K7
        snap.data['i2c_sys_10k'] = io.bool__system_bus_10K
        snap.data['i2c_pld_4k7'] = io.bool__payload_bus_4K7
        snap.data['i2c_pld_10k'] = io.bool__payload_bus_10K

        logger.info(f"  Snapshot '{label}': uptime={snap.data['uptime']}s, "
                     f"POR={snap.data['por_count']}, "
                     f"faults={snap.total_fault_count}")
        return snap

    @property
    def total_fault_count(self) -> int:
        return (self.data.get('hard_fault_count', 0) +
                self.data.get('mem_fault_count', 0) +
                self.data.get('bus_fault_count', 0) +
                self.data.get('usage_fault_count', 0))

    @property
    def total_boot_count(self) -> int:
        """Total number of resets (all counter types summed)."""
        return sum(self.data.get(k, 0) for k in [
            'por_count', 'wwd_count', 'iwd_count', 'lpr_count',
            'rst_pin_count', 'bor_count',
            'hard_fault_count', 'mem_fault_count', 'bus_fault_count', 'usage_fault_count',
        ])

    def save_csv(self, filepath: str):
        """Save snapshot to a CSV file."""
        os.makedirs(os.path.dirname(filepath) or '.', exist_ok=True)
        with open(filepath, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=self.FIELDS)
            writer.writeheader()
            writer.writerow(self.data)
        logger.info(f"  Snapshot saved to {filepath}")

    @staticmethod
    def load_csv(filepath: str) -> 'OBCSnapshot':
        """Load a snapshot from a CSV file."""
        snap = OBCSnapshot()
        with open(filepath, 'r') as f:
            reader = csv.DictReader(f)
            row = next(reader)
            # Convert numeric fields back to int
            for key, val in row.items():
                try:
                    snap.data[key] = int(val)
                except (ValueError, TypeError):
                    snap.data[key] = val
        return snap

    def gpo_active_pins(self) -> list[str]:
        """Return list of GPO port names that have active=1."""
        active = []
        for name in ['gpo_1', 'gpo_2', 'gpo_3', 'gpo_5', 'gpo_4_6', 'gpo_7', 'gpo_8']:
            if self.data.get(f'{name}_active', 0):
                active.append(name)
        return active


class SnapshotComparator:
    """Compares two OBC snapshots and reports anomalies."""

    def __init__(self, pre: OBCSnapshot, post: OBCSnapshot):
        self.pre = pre
        self.post = post
        self.anomalies: list[str] = []

    def check_boot_count_unchanged(self) -> bool:
        """Check that no unexpected resets occurred (POR count unchanged)."""
        pre_por = self.pre.data.get('por_count', 0)
        post_por = self.post.data.get('por_count', 0)
        if post_por > pre_por:
            self.anomalies.append(
                f"POR count incremented: {pre_por} -> {post_por} "
                f"(OBC reset {post_por - pre_por} time(s) during test)")
            return False
        # Check all reset counters
        for key in ['wwd_count', 'iwd_count', 'hard_fault_count',
                     'mem_fault_count', 'bus_fault_count', 'usage_fault_count']:
            pre_val = self.pre.data.get(key, 0)
            post_val = self.post.data.get(key, 0)
            if post_val > pre_val:
                self.anomalies.append(
                    f"{key} incremented: {pre_val} -> {post_val}")
        return len(self.anomalies) == 0

    def check_gpo_unchanged(self) -> bool:
        """Check that no GPO pins changed state during the test."""
        changed = []
        for name in ['gpo_1', 'gpo_2', 'gpo_3', 'gpo_5', 'gpo_4_6', 'gpo_7', 'gpo_8']:
            for suffix in ['nvm', 'active']:
                key = f'{name}_{suffix}'
                pre_val = self.pre.data.get(key, 0)
                post_val = self.post.data.get(key, 0)
                if pre_val != post_val:
                    changed.append(f"{key}: {pre_val} -> {post_val}")
        if changed:
            self.anomalies.append(
                f"GPO state changed: {'; '.join(changed)}")
            return False
        return True

    def check_uptime_continuous(self) -> bool:
        """Check that uptime is continuous (no reset during test)."""
        pre_up = self.pre.data.get('uptime', 0)
        post_up = self.post.data.get('uptime', 0)
        if post_up < pre_up:
            self.anomalies.append(
                f"Uptime decreased: {pre_up}s -> {post_up}s (OBC likely reset)")
            return False
        return True

    def check_no_new_faults(self) -> bool:
        """Check that no new fault counters appeared."""
        pre_faults = self.pre.total_fault_count
        post_faults = self.post.total_fault_count
        if post_faults > pre_faults:
            self.anomalies.append(
                f"New faults detected: {pre_faults} -> {post_faults}")
            return False
        return True

    def check_gpo_all_inactive(self) -> bool:
        """Check that no GPO pins are active (pre-test requirement)."""
        active = self.pre.gpo_active_pins()
        if active:
            self.anomalies.append(
                f"GPO pins active before test (should be inactive): {active}")
            return False
        return True

    def run_all_checks(self) -> list[str]:
        """Run all comparison checks and return list of anomalies."""
        self.anomalies = []
        self.check_boot_count_unchanged()
        self.check_gpo_unchanged()
        self.check_uptime_continuous()
        self.check_no_new_faults()
        return self.anomalies
