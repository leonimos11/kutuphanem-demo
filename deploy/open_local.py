#!/usr/bin/env python3
"""Run the local library while its browser is in use."""

import argparse
import contextlib
import fcntl
import json
import mimetypes
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

PROJECT = Path(__file__).resolve().parent.parent
STATIC = PROJECT / "static"
HOME = Path(os.environ.get("LIBRARY_HOME", PROJECT / "instance")).resolve()
PORT = int(os.environ.get("LIBRARY_PORT", "8766"))
URL = f"http://127.0.0.1:{PORT}"
LEASE_SECONDS = 300
FIND_STATIC = re.compile(r"[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*")


class Activity:
    def __init__(self, application):
        from kutuphane.phone_access import accept_phone

        self.application = application
        self.accept_phone = accept_phone
        self.last_seen = time.monotonic()
        self.in_flight = 0
        self.lock = threading.Lock()

    def __call__(self, environ, respond):
        host = environ.get("HTTP_HOST")
        if environ.get("REMOTE_ADDR") != "127.0.0.1":
            respond("400 Bad Request", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return []
        if host == f"127.0.0.1:{PORT}":
            environ["LIBRARY_LOCAL"] = "1"
        elif not self.accept_phone(HOME, environ):
            respond("400 Bad Request", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return []
        environ.pop("HTTP_X_LIBRARY_MOBILE_TOKEN", None)
        environ.pop("HTTP_X_LIBRARY_MOBILE_CLIENT", None)
        environ.pop("HTTP_X_FORWARDED_FOR", None)
        with self.lock:
            self.last_seen = time.monotonic()
            self.in_flight += 1
        try:
            path = environ.get("PATH_INFO", "")
            if path.startswith("/statik/"):
                result = serve_static(environ, respond)
            else:
                result = self.application(environ, respond)
        except BaseException:
            with self.lock:
                self.in_flight -= 1
            raise
        return self.finish(result)

    def finish(self, result):
        try:
            yield from result
        finally:
            try:
                if hasattr(result, "close"):
                    result.close()
            finally:
                with self.lock:
                    self.in_flight -= 1

    def expired(self):
        with self.lock:
            return self.in_flight == 0 and time.monotonic() - self.last_seen > LEASE_SECONDS


def serve_static(environ, respond):
    method = environ.get("REQUEST_METHOD")
    headers = [("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-cache"),
               ("Cross-Origin-Resource-Policy", "same-origin")]
    parts = environ["PATH_INFO"].removeprefix("/statik/").split("/")
    if method not in {"GET", "HEAD"}:
        respond("405 Method Not Allowed", headers + [("Allow", "GET, HEAD")])
        return [b""]
    if not all(FIND_STATIC.fullmatch(part) for part in parts):
        respond("404 Not Found", headers)
        return [b""]
    path = STATIC.joinpath(*parts)
    if not path.is_file() or not path.resolve().is_relative_to(STATIC):
        respond("404 Not Found", headers)
        return [b""]
    content_type = "application/wasm" if path.suffix == ".wasm" else (
        "application/javascript" if path.suffix == ".js" else
        mimetypes.guess_type(path)[0] or "application/octet-stream"
    )
    headers.extend([("Content-Type", content_type), ("Content-Length", str(path.stat().st_size))])
    respond("200 OK", headers)
    if method == "HEAD":
        return [b""]

    def read():
        with path.open("rb") as file:
            while chunk := file.read(64 * 1024):
                yield chunk
    return read()


def configure():
    config = HOME / "config.json"
    if not config.exists():
        with config.open("x") as file:
            json.dump({"secret_key": secrets.token_urlsafe(48)}, file)
    os.environ.update(LIBRARY_MODE="local", LIBRARY_HOME=str(HOME), LIBRARY_CONFIG=str(config),
                      DJANGO_SETTINGS_MODULE="kutuphane.settings")
    sys.path.insert(0, str(PROJECT))


def _serve():
    configure()
    from django.core.management import call_command
    from django.db import connections
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server
    activity = Activity(get_wsgi_application())
    from operations import storage
    storage.init_storage()
    call_command("migrate", interactive=False, verbosity=0)
    server = create_server(
        activity, host="127.0.0.1", port=PORT, threads=4,
        max_request_body_size=14 * 1024 * 1024, ident="Kutuphane",
        channel_timeout=60, connection_limit=60,
    )
    stopped = threading.Event()
    backup_in_progress = threading.Event()

    def daily():
        while not stopped.is_set():
            backup_in_progress.set()
            try:
                storage.backup(daily=True)
                with storage.file_lock("maintenance", exclusive=False, blocking=False):
                    call_command("clearsessions", verbosity=0)
            except (storage.BackupError, OSError) as exc:
                print(f"Yedekleme uyarısı: {exc}", file=sys.stderr, flush=True)
            finally:
                connections.close_all()
                backup_in_progress.clear()
            stopped.wait(600)

    idle = threading.Thread(target=daily, daemon=True)

    def close_when_idle():
        while not stopped.wait(15):
            if activity.expired() and not backup_in_progress.is_set():
                os.kill(os.getpid(), signal.SIGTERM)
                return

    def shutdown(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)
    idle.start()
    threading.Thread(target=close_when_idle, daemon=True).start()
    print(URL, flush=True)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        stopped.set()
        server.task_dispatcher.shutdown()
        server.close()
        idle.join(timeout=10)


def ready():
    try:
        with urlopen(URL + "/yerel-api/canli/", timeout=1) as response:
            return response.status == 204 and response.headers.get("Server") == "Kutuphane"
    except (URLError, OSError):
        return False


def start_background():
    if ready():
        print(URL)
        return
    with (HOME / "launcher.log").open("a") as log:
        process = subprocess.Popen(
            [sys.executable, __file__], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True,
        )
    cutoff = time.monotonic() + 15
    while time.monotonic() < cutoff:
        if ready():
            print(URL)
            return
        if process.poll() is not None and process.returncode:
            break
        time.sleep(0.15)
    raise RuntimeError("Kütüphane başlatılamadı. Yerel başlatma günlüğünü kontrol edin.")


def main():
    parser = argparse.ArgumentParser(description="Kişisel kütüphanenin yerel tarayıcı oturumu")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--arka-plan", action="store_true")
    mode.add_argument("--durum", action="store_true")
    options = parser.parse_args()
    if options.durum:
        if ready():
            print(URL)
            return
        parser.exit(1, "Kütüphane çalışmıyor.\n")
    os.umask(0o077)
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if options.arka_plan:
        start_background()
        return
    with (HOME / "server.lock").open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not ready():
                raise RuntimeError("Başlatma devam ediyor veya yerel bağlantı kullanılamıyor.")
            print(URL, flush=True)
            return
        with contextlib.suppress(KeyboardInterrupt):
            _serve()


if __name__ == "__main__":
    main()
