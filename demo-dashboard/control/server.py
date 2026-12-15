"""Replay control for the dashboard's Live alert feed.

POST /control/start  starts a loop: reset Spark (clears the feed), replay the
                     Beauty reviews through Kafka, pause, then go again.
POST /control/stop   stops the loop (the feed keeps what it has).
GET  /control/status what the loop is doing right now.
"""
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import docker

SPARK = os.environ.get("SPARK_CONTAINER", "bad-reviews-stream-spark-1")
KAFKA = os.environ.get("KAFKA", "kafka:29092")
DATA = os.environ.get("DATA", "/data/reviews_sample.parquet")
SPEED = os.environ.get("DAYS_PER_SECOND", "7")
PAUSE = float(os.environ.get("PAUSE_SECONDS", "20"))

lock = threading.Lock()
stop_evt = threading.Event()
state = {"phase": "stopped", "cycle": 0, "progress": "", "error": ""}
worker = None
proc = None


def update(**kw):
    with lock:
        state.update(kw)


def reset_spark():
    """Restart the Spark consumer (it clears the live tables on start) and wait until it listens."""
    client = docker.from_env()
    spark = client.containers.get(SPARK)
    since = int(time.time()) - 1
    spark.restart(timeout=5)
    deadline = time.time() + 180
    while time.time() < deadline and not stop_evt.is_set():
        if b"Start the producer now" in spark.logs(since=since):
            return True
        time.sleep(2)
    return False


def loop():
    global proc
    try:
        while not stop_evt.is_set():
            with lock:
                state["cycle"] += 1
            update(phase="resetting", progress="Clearing the feed and restarting Spark", error="")
            if not reset_spark():
                if not stop_evt.is_set():
                    update(error="Spark did not come back in time")
                break
            update(phase="replaying", progress="Starting the replay")
            proc = subprocess.Popen(
                ["python", "-u", "/app/producer.py", "--data", DATA, "--kafka", KAFKA,
                 "--days-per-second", SPEED],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                line = line.strip()
                if line:
                    update(progress=line)
            proc.wait()
            if stop_evt.is_set():
                break
            if proc.returncode != 0:
                update(error=f"Replay stopped with code {proc.returncode}")
                break
            update(phase="pausing", progress=f"Replay done. Starting again in {PAUSE:.0f} s")
            stop_evt.wait(PAUSE)
    except Exception as exc:  # shown on the page instead of failing silently
        update(error=str(exc))
    finally:
        proc = None
        update(phase="stopped")


class Handler(BaseHTTPRequestHandler):
    def reply(self, code=200):
        with lock:
            body = json.dumps(state).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200 if self.path.rstrip("/") == "/control/status" else 404)

    def do_POST(self):
        global worker
        path = self.path.rstrip("/")
        if path == "/control/start":
            if worker is None or not worker.is_alive():
                stop_evt.clear()
                update(cycle=0, error="")
                worker = threading.Thread(target=loop, daemon=True)
                worker.start()
                update(phase="resetting", progress="Starting")
            self.reply()
        elif path == "/control/stop":
            stop_evt.set()
            p = proc
            if p and p.poll() is None:
                p.terminate()
            update(phase="stopping" if worker and worker.is_alive() else "stopped")
            self.reply()
        else:
            self.reply(404)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
