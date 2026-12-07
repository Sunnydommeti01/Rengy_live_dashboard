"""One process-wide background worker; no Streamlit calls from its thread."""
import os
import sys
import subprocess
import threading
import time
import logging
from pathlib import Path

_lock = threading.Lock()
_manager = None

class Manager:
    def __init__(self, credentials, interval):
        self.credentials = dict(credentials)
        self.interval = max(60, interval)
        self.wake = threading.Event()
        self.status = 'Starting'
        self.thread = threading.Thread(target=self.run, daemon=True, name='rengy-refresh')
        self.thread.start()

    def request_refresh(self):
        if self.status != "Extracting data":
            self.wake.set()

    def run(self):
        while True:
            self.wake.clear()
            self.status = 'Extracting data'
            started = time.monotonic()
            logging.warning('Rengy refresh started')
            try:
                env = dict(os.environ, **self.credentials, PYTHONUNBUFFERED='1')
                result = subprocess.run([sys.executable, str(Path(__file__).with_name('extract.py'))], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3600)
                self.status = 'Refresh successful' if result.returncode == 0 else 'Refresh failed; last successful data retained'
                logging.warning('Rengy refresh exit code=%s', result.returncode)
            except subprocess.TimeoutExpired:
                self.status = 'Refresh timed out; last successful data retained'
            except Exception:
                self.status = 'Refresh failed; contact administrator'
            logging.warning("Rengy refresh elapsed %.1f seconds; %s", time.monotonic()-started, self.status)
            self.wake.wait(self.interval)

def start_worker(credentials, interval=300):
    global _manager
    with _lock:
        if _manager is None or not _manager.thread.is_alive():
            _manager = Manager(credentials, interval)
        return _manager
