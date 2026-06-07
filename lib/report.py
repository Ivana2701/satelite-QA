"""
Test reporting module. Generates HTML reports for clean room test sessions.
"""

import json
import os
from datetime import datetime


class TestResult:
    PASS = "PASS"
    FAIL = "FAIL"
    SKIP = "SKIP"
    ERROR = "ERROR"

    def __init__(self, test_id: str, name: str, status: str,
                 details: str = "", duration_sec: float = 0.0,
                 expected: str = "", actual: str = ""):
        self.test_id = test_id
        self.name = name
        self.status = status
        self.details = details
        self.duration_sec = duration_sec
        self.expected = expected
        self.actual = actual
        self.timestamp = datetime.now().isoformat()


class TestReport:
    def __init__(self, session_info: dict = None):
        self.results: list[TestResult] = []
        self.session_info = session_info or {}
        self.start_time = datetime.now()

    def add_result(self, result: TestResult):
        self.results.append(result)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.status == TestResult.PASS)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == TestResult.FAIL)

    @property
    def errors(self) -> int:
        return sum(1 for r in self.results if r.status == TestResult.ERROR)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == TestResult.SKIP)

    def generate_html(self, output_path: str):
        duration = (datetime.now() - self.start_time).total_seconds()
        status_colors = {
            TestResult.PASS: "#27ae60",
            TestResult.FAIL: "#e74c3c",
            TestResult.ERROR: "#e67e22",
            TestResult.SKIP: "#95a5a6",
        }

        rows = ""
        for r in self.results:
            color = status_colors.get(r.status, "#333")
            rows += f"""
            <tr>
                <td>{r.test_id}</td>
                <td>{r.name}</td>
                <td style="color: {color}; font-weight: bold;">{r.status}</td>
                <td>{r.expected}</td>
                <td>{r.actual}</td>
                <td>{r.duration_sec:.2f}s</td>
                <td>{r.details}</td>
                <td>{r.timestamp}</td>
            </tr>"""

        html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Satellite I&Q Test Report</title>
    <style>
        body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
        .header {{ background: #2c3e50; color: white; padding: 20px; border-radius: 5px; }}
        .summary {{ display: flex; gap: 20px; margin: 20px 0; }}
        .summary-card {{ background: white; padding: 15px 25px; border-radius: 5px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); text-align: center; }}
        .summary-card h2 {{ margin: 0; font-size: 2em; }}
        .summary-card p {{ margin: 5px 0 0; color: #666; }}
        .pass {{ color: #27ae60; }}
        .fail {{ color: #e74c3c; }}
        .info-table {{ background: white; padding: 15px; border-radius: 5px; margin-bottom: 20px; }}
        .info-table td {{ padding: 4px 12px; }}
        table.results {{ width: 100%; border-collapse: collapse; background: white; border-radius: 5px; overflow: hidden; }}
        table.results th {{ background: #34495e; color: white; padding: 10px; text-align: left; }}
        table.results td {{ padding: 8px 10px; border-bottom: 1px solid #eee; font-size: 0.9em; }}
        table.results tr:hover {{ background: #f0f0f0; }}
    </style>
</head>
<body>
    <div class="header">
        <h1>Satellite Integration & Qualification - Test Report</h1>
        <p>Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    </div>

    <div class="summary">
        <div class="summary-card"><h2>{self.total}</h2><p>Total Tests</p></div>
        <div class="summary-card"><h2 class="pass">{self.passed}</h2><p>Passed</p></div>
        <div class="summary-card"><h2 class="fail">{self.failed}</h2><p>Failed</p></div>
        <div class="summary-card"><h2>{self.errors}</h2><p>Errors</p></div>
        <div class="summary-card"><h2>{self.skipped}</h2><p>Skipped</p></div>
        <div class="summary-card"><h2>{duration:.1f}s</h2><p>Duration</p></div>
    </div>

    <div class="info-table">
        <h3>Session Information</h3>
        <table>
            <tr><td><b>Operator:</b></td><td>{self.session_info.get('operator', 'N/A')}</td></tr>
            <tr><td><b>Clean Room ID:</b></td><td>{self.session_info.get('clean_room_id', 'N/A')}</td></tr>
            <tr><td><b>Session ID:</b></td><td>{self.session_info.get('session_id', 'N/A')}</td></tr>
            <tr><td><b>OBC FW Version:</b></td><td>{self.session_info.get('firmware_version', 'N/A')}</td></tr>
            <tr><td><b>Connection:</b></td><td>{self.session_info.get('connection_type', 'N/A')}</td></tr>
        </table>
    </div>

    <h3>Test Results</h3>
    <table class="results">
        <thead>
            <tr>
                <th>Test ID</th>
                <th>Test Name</th>
                <th>Status</th>
                <th>Expected</th>
                <th>Actual</th>
                <th>Duration</th>
                <th>Details</th>
                <th>Timestamp</th>
            </tr>
        </thead>
        <tbody>{rows}
        </tbody>
    </table>
</body>
</html>"""

        os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(html)

    def generate_json(self, output_path: str):
        data = {
            "session_info": self.session_info,
            "start_time": self.start_time.isoformat(),
            "end_time": datetime.now().isoformat(),
            "summary": {
                "total": self.total,
                "passed": self.passed,
                "failed": self.failed,
                "errors": self.errors,
                "skipped": self.skipped,
            },
            "results": [
                {
                    "test_id": r.test_id,
                    "name": r.name,
                    "status": r.status,
                    "expected": r.expected,
                    "actual": r.actual,
                    "duration_sec": r.duration_sec,
                    "details": r.details,
                    "timestamp": r.timestamp,
                }
                for r in self.results
            ],
        }
        os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
