#!/usr/bin/env python3
"""
Satellite Integration & Qualification - Test Runner
Usage:
    python run_tests.py                          # Run all tests
    python run_tests.py --suite obc              # Run only OBC tests
    python run_tests.py --suite conops telemetry  # Run ConOps + Telemetry
    python run_tests.py --mock                   # Dry-run with mock transport
    python run_tests.py --list                   # List available test suites
"""

import argparse
import logging
import os
import sys
from datetime import datetime

import yaml

# Ensure lib/ is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.transport import create_transport
from lib.satellite_client import SatelliteClient
from lib.report import TestReport

from tests.test_obc import OBCTestSuite
from tests.test_conops import ConOpsTestSuite
from tests.test_telemetry import TelemetryTestSuite
from tests.test_beacons import BeaconsTestSuite
from tests.test_integration import IntegrationTestSuite
from tests.test_vibration import VibrationTestSuite
from tests.test_tvac import TVACTestSuite

SUITE_MAP = {
    'obc': OBCTestSuite,
    'conops': ConOpsTestSuite,
    'telemetry': TelemetryTestSuite,
    'beacons': BeaconsTestSuite,
    'integration': IntegrationTestSuite,
    'vibration': VibrationTestSuite,
    'tvac': TVACTestSuite,
}

DEFAULT_ORDER = ['obc', 'conops', 'telemetry', 'beacons', 'integration',
                 'vibration', 'tvac']


def setup_logging(verbose: bool = False):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%H:%M:%S',
    )


def load_config(config_path: str) -> dict:
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def main():
    parser = argparse.ArgumentParser(
        description='Satellite I&Q Test Runner')
    parser.add_argument('--config', default='config/test_config.yaml',
                        help='Path to test configuration YAML')
    parser.add_argument('--suite', nargs='+', choices=list(SUITE_MAP.keys()),
                        help='Test suites to run (default: all)')
    parser.add_argument('--mock', action='store_true',
                        help='Use mock transport (dry-run without hardware)')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='Enable verbose/debug logging')
    parser.add_argument('--list', action='store_true',
                        help='List available test suites and exit')
    parser.add_argument('--operator', default='',
                        help='Operator name for the report')
    parser.add_argument('--clean-room-id', default='',
                        help='Clean room identifier')
    parser.add_argument('--output', default='',
                        help='Output report path (default: auto-generated)')
    args = parser.parse_args()

    if args.list:
        print("Available test suites:")
        for name, cls in SUITE_MAP.items():
            test_count = len([m for m in dir(cls) if m.startswith('test_')])
            doc = (cls.__doc__ or cls.__name__).strip().split('\n')[0]
            print(f"  {name:15s} - {doc} ({test_count} tests)")
        return

    setup_logging(args.verbose)
    logger = logging.getLogger('runner')

    # Load config
    config_path = os.path.join(os.path.dirname(__file__), args.config)
    config = load_config(config_path)

    # Override connection type for mock mode
    if args.mock:
        config['connection']['type'] = 'mock'

    # Create transport and client
    transport = create_transport(config)
    client = SatelliteClient(transport)

    # Determine suites to run
    suites_to_run = args.suite or DEFAULT_ORDER

    # Session info
    session_info = {
        'operator': args.operator or config.get('reporting', {}).get('operator', ''),
        'clean_room_id': args.clean_room_id or config.get('reporting', {}).get('clean_room_id', ''),
        'session_id': datetime.now().strftime('%Y%m%d_%H%M%S'),
        'firmware_version': config.get('obc', {}).get('firmware_version', 'N/A'),
        'connection_type': config['connection']['type'],
        'suites': ', '.join(suites_to_run),
    }

    report = TestReport(session_info)

    # Connect
    logger.info("=" * 60)
    logger.info("Satellite Integration & Qualification - Test Session")
    logger.info("=" * 60)
    logger.info(f"Operator: {session_info['operator'] or 'N/A'}")
    logger.info(f"Connection: {config['connection']['type']}")
    logger.info(f"Suites: {', '.join(suites_to_run)}")
    logger.info("=" * 60)

    try:
        client.connect()
        logger.info("Connected to satellite.")

        for suite_name in suites_to_run:
            logger.info(f"\n{'='*60}")
            logger.info(f"Running suite: {suite_name.upper()}")
            logger.info(f"{'='*60}")

            suite_cls = SUITE_MAP[suite_name]
            suite = suite_cls(client, config)
            results = suite.run_all()
            for r in results:
                report.add_result(r)

    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
    finally:
        try:
            client.disconnect()
        except Exception:
            pass

    # Generate report
    report_dir = os.path.join(os.path.dirname(__file__),
                              config.get('reporting', {}).get('output_dir', 'reports'))
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

    if args.output:
        html_path = args.output
    else:
        html_path = os.path.join(report_dir, f'test_report_{timestamp}.html')

    json_path = html_path.rsplit('.', 1)[0] + '.json'

    report.generate_html(html_path)
    report.generate_json(json_path)

    # Print summary
    print(f"\n{'='*60}")
    print(f"TEST SESSION SUMMARY")
    print(f"{'='*60}")
    print(f"Total:   {report.total}")
    print(f"Passed:  {report.passed}")
    print(f"Failed:  {report.failed}")
    print(f"Errors:  {report.errors}")
    print(f"Skipped: {report.skipped}")
    print(f"{'='*60}")
    print(f"HTML Report: {html_path}")
    print(f"JSON Report: {json_path}")

    # Exit with error code if any failures
    sys.exit(1 if (report.failed + report.errors) > 0 else 0)


if __name__ == '__main__':
    main()
