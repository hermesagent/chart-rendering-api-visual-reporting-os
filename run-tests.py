#!/usr/bin/env python3
import http.server
import threading
import json
import os
import time
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PORT = 9877
RESULTS_DIR = ROOT / "test-results"
RESULTS_DIR.mkdir(exist_ok=True)

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)
    def log_message(self, format, *args):
        pass  # Suppress server logs

# Start server in background
server = http.server.HTTPServer(("", PORT), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
print(f"Static server started on port {PORT}")

from playwright.sync_api import sync_playwright

console_logs = []
page_errors = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    page = context.new_page()

    page.on("console", lambda msg: console_logs.append(msg.text))
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    print("Loading test suite...")
    page.goto(f"http://localhost:{PORT}/tests/test-suite.html?autorun", wait_until="networkidle", timeout=30000)

    print("Waiting for tests to complete...")
    test_results = None
    max_wait = 120  # seconds
    start = time.time()

    while time.time() - start < max_wait:
        # Check console logs for results
        for log in console_logs:
            if log.startswith("TEST_RESULTS_JSON:"):
                test_results = json.loads(log.replace("TEST_RESULTS_JSON:", ""))
                break
        if test_results:
            break

        status_text = page.text_content("#status") or ""
        if status_text.startswith("Done"):
            time.sleep(1)
            for log in console_logs:
                if log.startswith("TEST_RESULTS_JSON:"):
                    test_results = json.loads(log.replace("TEST_RESULTS_JSON:", ""))
                    break
            break
        if status_text.startswith("FAILED"):
            print(f"App failed to load: {status_text}")
            break

        time.sleep(1)

    # Scrape detailed results
    detailed_results = page.evaluate("""() => {
        const groups = document.querySelectorAll('.group');
        const results = [];
        groups.forEach(group => {
            const header = group.querySelector('.group-header h2');
            const badge = group.querySelector('.badge');
            const tests = [];
            group.querySelectorAll('.test-row').forEach(row => {
                const nameEl = row.querySelector('.name');
                const timeEl = row.querySelector('.time');
                const errorEl = row.querySelector('.error');
                let name = 'Unknown';
                if (nameEl) {
                    name = nameEl.childNodes[0] ? nameEl.childNodes[0].textContent.trim() : nameEl.textContent.trim();
                }
                tests.push({
                    name: name,
                    status: row.classList.contains('pass') ? 'PASS' : row.classList.contains('fail') ? 'FAIL' : 'UNKNOWN',
                    time: timeEl ? timeEl.textContent.trim() : '',
                    error: errorEl ? errorEl.textContent.trim() : null,
                });
            });
            results.push({
                group: header ? header.textContent.trim() : 'Unknown',
                badge: badge ? badge.textContent.trim() : '',
                tests: tests,
            });
        });
        return results;
    }""")

    browser.close()

# Print results
print()
print("=" * 80)
print("CHART STUDIO TEST SUITE RESULTS")
print("=" * 80)

if test_results:
    print(f"\nTimestamp: {test_results.get('timestamp', 'N/A')}")
    print(f"Total: {test_results['total']} | Passed: {test_results['passed']} | Failed: {test_results['failed']} | Skipped: {test_results['skipped']}")
    print(f"Overall: {'SUCCESS' if test_results['success'] else 'FAILURE'}")
else:
    print("\nWARNING: Could not extract JSON test results from console")

for group in detailed_results:
    print(f"\n--- {group['group']} [{group['badge']}] ---")
    for test in group['tests']:
        icon = "PASS" if test['status'] == 'PASS' else "FAIL" if test['status'] == 'FAIL' else "????"
        print(f"  [{icon}] {test['name']} ({test['time']})")
        if test.get('error'):
            print(f"         ERROR: {test['error']}")

if page_errors:
    print("\n--- Page Errors ---")
    for e in page_errors:
        print(f"  {e}")

print("\n" + "=" * 80)

# Write results to file
full_results = {
    "summary": test_results or {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "success": False},
    "details": detailed_results,
    "pageErrors": page_errors,
    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
}
results_path = RESULTS_DIR / "results.json"
with open(results_path, "w") as f:
    json.dump(full_results, f, indent=2)
print(f"Results written to {results_path}")

server.shutdown()
sys.exit(0 if test_results and test_results.get("success") else 1)
