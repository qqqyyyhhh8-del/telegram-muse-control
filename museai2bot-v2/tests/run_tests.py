#!/usr/bin/env python3
"""Independent offline test runner.

Runs the source test suite in an isolated temporary HOME with a
mocked credential library and no network use: every Telegram call in
the suite is mocked, subprocesses inherit the isolated HOME, and the
suite resolves bin/ relative to the source layout (tests/../bin) or
$MUSEAI2BOT_BIN. Works on a clean Python 3.12 Linux checkout.

Usage: python3 tests/run_tests.py
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

MOCK_CREDENTIALS = '''
class DynamicCredentialError(Exception):
    pass

def dynamic_credential_entry(*args, **kwargs):
    return {"surrogate": "hsurr:mock",
            "placement": {"url_path_segment": "/bot{}"}}

def ensure_allowed_url(url, allowed_hosts):
    from urllib.parse import urlparse
    if urlparse(url).hostname not in allowed_hosts:
        raise DynamicCredentialError("host not allowed")

def read_response_body(response, chunk_size=65536):
    chunks = []
    while True:
        chunk = response.read(chunk_size)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)

def read_json_response(response):
    import json
    return json.loads(read_response_body(response).decode("utf-8"))
'''


def main():
    with tempfile.TemporaryDirectory(prefix="museai2bot-test-home-") as home:
        return run_suites(home)


def run_suites(home):
    mock_dir = os.path.join(home, "mocklib")
    os.makedirs(mock_dir)
    open(os.path.join(mock_dir, "dynamic_credentials.py"), "w").write(
        MOCK_CREDENTIALS)
    env = dict(os.environ)
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = home
    env["PYTHONPATH"] = mock_dir + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("MUSEAI2BOT_STATE", None)
    # Prefer packaged layout; fall back to deployed connector bin.
    packaged_bin = os.path.join(ROOT, "bin")
    if os.path.isfile(os.path.join(packaged_bin, "telegram.py")):
        env["MUSEAI2BOT_BIN"] = packaged_bin
    elif "MUSEAI2BOT_BIN" not in env:
        deployed = os.path.expanduser(
            "~/workspace/custom-connectors/custom.telegram/bin")
        if os.path.isfile(os.path.join(deployed, "telegram.py")):
            env["MUSEAI2BOT_BIN"] = deployed
    for suite in ('test_offline.py', 'test_watchdog_groups.py'):
        result = subprocess.run([sys.executable, os.path.join(HERE, suite)],
                                env=env, timeout=180)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
