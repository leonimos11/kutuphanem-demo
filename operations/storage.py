import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.utils import timezone

from catalog.library import COVER_KEY

ARCHIVE_ID = re.compile(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}")
MAX_DATABASE = 2 * 1024**3
MAX_COVERS = 100_000
MAX_COVER = 2 * 1024**2


class BackupError(Exception):
    pass


class BusyError(BackupError):
    pass


def _sync_dir(path):
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write_json(path, payload):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temporary = output.name
        json.dump(payload, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    try:
        os.replace(temporary, path)
        _sync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextlib.contextmanager
def file_lock(name, exclusive, blocking=True):
    with (settings.DATA_HOME / f"{name}.lock").open("a") as lock:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(lock.fileno(), mode | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise BusyError("Bakım sürüyor. Biraz sonra tekrar deneyin.") from exc
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def init_storage():
    home = settings.DATA_HOME
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with file_lock("maintenance", exclusive=True):
        generations = home / "generations"
        generations.mkdir(exist_ok=True, mode=0o700)
        if not (home / "live").exists():
            generation = generations / uuid.uuid4().hex
            generation.mkdir(mode=0o700)
            (generation / "covers").mkdir(mode=0o700)
            _activate(generation)
        for path in (settings.BACKUP_ROOT, settings.BACKUP_ROOT / "objects", settings.BACKUP_ROOT / "snapshots"):
            path.mkdir(exist_ok=True, mode=0o700)


def _activate(generation):
    home = settings.DATA_HOME
    temporary = home / f".live-{uuid.uuid4().hex}"
    temporary.symlink_to(generation.relative_to(home), target_is_directory=True)
    try:
        os.replace(temporary, home / "live")
        _sync_dir(home)
    finally:
        temporary.unlink(missing_ok=True)


def _checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _copy_file(src, dst):
    shutil.copyfile(src, dst)
    dst.chmod(0o600)
    with dst.open("rb") as copied:
        os.fsync(copied.fileno())


def _db(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)


def _inspect_database(path):
    with contextlib.closing(_db(path)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("SQLite bütünlük kontrolü başarısız.")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("Veritabanı ilişkileri geçersiz.")
        keys = {key for (key,) in db.execute("SELECT DISTINCT cover_key FROM catalog_book WHERE cover_key <> ''")}
        migrations = set(db.execute("SELECT app, name FROM django_migrations"))
        if not migrations or any(not isinstance(key, str) or not COVER_KEY.fullmatch(key) for key in keys):
            raise BackupError("Yedekte geçersiz veritabanı veya kapak kimliği var.")
        return keys, migrations


def _snapshot_directory(identifier):
    if not ARCHIVE_ID.fullmatch(identifier):
        raise BackupError("Geçersiz yedek kimliği.")
    path = settings.BACKUP_ROOT / "snapshots" / identifier
    if not path.is_dir():
        raise BackupError("Yedek dosyası bulunamadı.")
    return path


def _manifest(path):
    data = json.loads((path / "manifest.json").read_text())
    if (
        data.get("version") != 1 or data.get("id") != path.name
        or not isinstance(data.get("database"), str) or not COVER_KEY.fullmatch(data["database"])
        or not isinstance(data.get("covers"), list) or len(data["covers"]) > MAX_COVERS
        or any(not isinstance(key, str) or not COVER_KEY.fullmatch(key) for key in data["covers"])
        or not isinstance(data.get("created"), str)
    ):
        raise BackupError("Yedek bildirimi geçersiz.")
    return data


def _verify(path):
    manifest = _manifest(path)
    db = path / "library.sqlite3"
    if not db.is_file() or db.stat().st_size > MAX_DATABASE or _checksum(db) != manifest["database"]:
        raise BackupError("Yedek veritabanının sağlama toplamı eşleşmedi.")
    keys, migrations = _inspect_database(db)
    if sorted(keys) != manifest["covers"]:
        raise BackupError("Yedek kapak listesi veritabanıyla eşleşmedi.")
    objects = settings.BACKUP_ROOT / "objects"
    for key in keys:
        cover = objects / f"{key}.webp"
        if not cover.is_file() or cover.stat().st_size > MAX_COVER or _checksum(cover) != key:
            raise BackupError(f"Yedekte eksik veya bozuk kapak var ({key[:12]}).")
    return manifest, migrations


def history():
    entries = []
    snapshots = settings.BACKUP_ROOT / "snapshots"
    for path in sorted(snapshots.glob("*"), reverse=True):
        if not ARCHIVE_ID.fullmatch(path.name):
            continue
        try:
            entries.append(_manifest(path))
        except (OSError, ValueError, BackupError):
            entries.append({"id": path.name, "created": path.name, "kind": "Bozuk", "damaged": True})
    return entries


def last_run():
    try:
        return json.loads((settings.BACKUP_ROOT / "status.json").read_text())
    except (OSError, ValueError):
        return {}


def _new_backup(kind):
    now = timezone.now()
    identifier = f"{now.strftime('%Y%m%dT%H%M%S%fZ')}-{uuid.uuid4().hex[:8]}"
    snapshots = settings.BACKUP_ROOT / "snapshots"
    objects = settings.BACKUP_ROOT / "objects"
    with tempfile.TemporaryDirectory(prefix=".new-", dir=snapshots) as workspace:
        staged = Path(workspace) / identifier
        staged.mkdir(mode=0o700)
        snapshot = staged / "library.sqlite3"
        with contextlib.closing(_db(settings.DATA_HOME / "live" / "library.sqlite3")) as source:
            with contextlib.closing(sqlite3.connect(snapshot)) as destination:
                source.backup(destination, pages=256, sleep=0.03)
                destination.execute("PRAGMA journal_mode=DELETE")
        snapshot.chmod(0o600)
        with snapshot.open("rb") as file:
            os.fsync(file.fileno())
        keys, _ = _inspect_database(snapshot)
        for key in keys:
            name = f"{key}.webp"
            stored = objects / name
            if not stored.exists() or _checksum(stored) != key:
                source = settings.MEDIA_ROOT / name
                stage = staged / name
                _copy_file(source, stage)
                if _checksum(stage) != key:
                    raise BackupError(f"Kapak bütünlüğü doğrulanamadı ({key[:12]}).")
                os.replace(stage, stored)
        _sync_dir(objects)
        manifest = {
            "version": 1, "id": identifier, "created": now.isoformat(), "day": timezone.localdate().isoformat(),
            "kind": kind, "database": _checksum(snapshot), "covers": sorted(keys),
        }
        _write_json(staged / "manifest.json", manifest)
        _verify(staged)
        os.replace(staged, snapshots / identifier)
        _sync_dir(snapshots)
    return manifest


def _prune():
    entries = history()
    if any(item.get("damaged") for item in entries):
        return
    cutoff = timezone.localdate() - timedelta(days=30)
    keep = set()
    months = set()
    extra_count = {"Elle": 0, "Geri yükleme öncesi": 0, "Harici": 0}
    for item in entries:
        kind, day = item.get("kind"), item.get("day", "")
        if kind == "Günlük":
            if day >= cutoff.isoformat() or (day[:7] not in months and len(months) < 6):
                keep.add(item["id"])
            months.add(day[:7])
        elif kind in extra_count:
            extra_count[kind] += 1
            if extra_count[kind] <= 10:
                keep.add(item["id"])
        else:
            keep.add(item["id"])
    for item in entries:
        if item["id"] not in keep:
            shutil.rmtree(_snapshot_directory(item["id"]))
    needed = {key for item in entries if item["id"] in keep for key in item["covers"]}
    for path in (settings.BACKUP_ROOT / "objects").glob("*.webp"):
        if COVER_KEY.fullmatch(path.stem) and path.stem not in needed:
            path.unlink()


def _write_bundle(output, manifest, path):
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        archive.write(path / "library.sqlite3", "library.sqlite3")
        archive.write(path / "manifest.json", "manifest.json")
        for key in manifest["covers"]:
            name = f"{key}.webp"
            archive.write(settings.BACKUP_ROOT / "objects" / name, f"covers/{name}",
                          compress_type=zipfile.ZIP_STORED)


def _external_destination():
    path = Path(settings.EXTERNAL_BACKUP_PATH).resolve()
    if not path.is_dir() or path.stat().st_dev == settings.DATA_HOME.stat().st_dev:
        raise BackupError("Harici yedek diski bağlı değil veya hedef aynı disk üzerinde.")
    return path


def _copy_external(manifest):
    if not settings.EXTERNAL_BACKUP_PATH:
        return
    path = _external_destination()
    final = path / f"kutuphane-{manifest['id']}.zip"
    if final.exists():
        _verify_bundle(final)
        return
    with tempfile.NamedTemporaryFile(prefix=".kutuphane-", dir=path, delete=False) as file:
        temp = Path(file.name)
    try:
        _write_bundle(temp, manifest, _snapshot_directory(manifest["id"]))
        _verify_bundle(temp)
        with temp.open("rb") as file:
            os.fsync(file.fileno())
        os.replace(temp, final)
        _sync_dir(path)
    finally:
        temp.unlink(missing_ok=True)


def _verify_bundle(path):
    try:
        with zipfile.ZipFile(path) as bundle:
            files = _bundle_members(bundle)
            metadata = json.loads(bundle.read(files["manifest.json"]))
            with bundle.open(files["library.sqlite3"]) as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != metadata["database"]:
                    raise BackupError("Harici yedekte veritabanı doğrulanamadı.")
            for key in metadata["covers"]:
                with bundle.open(files[f"covers/{key}.webp"]) as file:
                    if hashlib.file_digest(file, "sha256").hexdigest() != key:
                        raise BackupError("Harici yedekte kapak doğrulanamadı.")
            if len(files) != len(metadata["covers"]) + 2:
                raise BackupError("Harici yedek dosya listesi geçersiz.")
    except (KeyError, ValueError, TypeError, zipfile.BadZipFile) as exc:
        raise BackupError("Harici yedek dosyası okunamadı.") from exc
    return metadata


def _bundle_members(bundle):
    files = {}
    for member in bundle.infolist():
        name = member.filename
        if name == "manifest.json":
            limit = 8 * 1024**2
        elif name == "library.sqlite3":
            limit = MAX_DATABASE
        elif re.fullmatch(r"covers/[0-9a-f]{64}\.webp", name):
            limit = MAX_COVER
        else:
            raise BackupError("Arşivde beklenmeyen dosya var.")
        if name in files or member.file_size > limit or len(files) >= MAX_COVERS + 2:
            raise BackupError("Arşiv dosya sınırlarını aşıyor.")
        files[name] = member
    return files


def backup(kind="Elle", daily=False):
    with file_lock("maintenance", exclusive=False), file_lock("backup", exclusive=True):
        try:
            day = timezone.localdate().isoformat()
            if daily:
                recent = next((row for row in history() if row.get("kind") == "Günlük" and row.get("day") == day), None)
                previous = last_run()
                if recent and (not settings.EXTERNAL_BACKUP_PATH or previous.get("external_id") == recent["id"]):
                    return recent
            else:
                recent = None
            item = recent or _new_backup("Günlük" if daily else kind)
            _copy_external(item)
            _prune()
            _write_json(settings.BACKUP_ROOT / "status.json", {
                "last_ok": timezone.now().isoformat(), "id": item["id"],
                "external_id": item["id"] if settings.EXTERNAL_BACKUP_PATH else "",
            })
            return item
        except (OSError, sqlite3.Error, ValueError, BackupError) as exc:
            status = last_run()
            status.update(last_error=timezone.now().isoformat(), error=str(exc))
            _write_json(settings.BACKUP_ROOT / "status.json", status)
            raise BackupError(str(exc)) from exc


def verify_backup(identifier):
    with file_lock("backup", exclusive=False):
        return _verify(_snapshot_directory(identifier))[0]


def bundle_backup(identifier):
    with file_lock("backup", exclusive=False):
        path = _snapshot_directory(identifier)
        manifest, _ = _verify(path)
        output = tempfile.TemporaryFile(dir=settings.BACKUP_ROOT)
        try:
            _write_bundle(output, manifest, path)
            output.seek(0)
            return output
        except BaseException:
            output.close()
            raise


def _migrate_generation(generation):
    with tempfile.TemporaryDirectory(prefix=".migrate-", dir=settings.DATA_HOME) as staging:
        (Path(staging) / "live").symlink_to(generation, target_is_directory=True)
        result = subprocess.run(
            [sys.executable, str(settings.BASE_DIR / "manage.py"), "migrate", "--noinput", "--verbosity=0"],
            env={**os.environ, "LIBRARY_HOME": staging}, capture_output=True, timeout=120, check=False,
        )
        if result.returncode != 0:
            raise BackupError("Yedek için veritabanı sürüm geçişi başarısız.")


def restore(identifier, *, maintenance_locked=False):
    maintenance = (contextlib.nullcontext() if maintenance_locked
                   else file_lock("maintenance", exclusive=True, blocking=False))
    with maintenance, file_lock("backup", exclusive=True):
        connections.close_all()
        path = _snapshot_directory(identifier)
        manifest, migrations = _verify(path)
        _, current_migrations = _inspect_database(settings.DATA_HOME / "live" / "library.sqlite3")
        if not migrations <= current_migrations:
            raise BackupError("Yedek daha yeni veya uyumsuz bir veritabanı sürümünden geliyor.")
        safety = _new_backup("Geri yükleme öncesi")
        generations = settings.DATA_HOME / "generations"
        current = (settings.DATA_HOME / "live").resolve()
        generation = generations / uuid.uuid4().hex
        generation.mkdir(mode=0o700)
        try:
            _copy_file(path / "library.sqlite3", generation / "library.sqlite3")
            if migrations != current_migrations:
                try:
                    _migrate_generation(generation)
                except subprocess.TimeoutExpired as exc:
                    raise BackupError("Yedek için veritabanı sürüm geçişi zaman aşımına uğradı.") from exc
            with contextlib.closing(sqlite3.connect(generation / "library.sqlite3")) as restored:
                restored.execute("DELETE FROM django_session")
                restored.commit()
            with (generation / "library.sqlite3").open("rb") as database:
                os.fsync(database.fileno())
            covers = generation / "covers"
            covers.mkdir(mode=0o700)
            for key in manifest["covers"]:
                name = f"{key}.webp"
                _copy_file(settings.BACKUP_ROOT / "objects" / name, covers / name)
            restored_keys, restored_migrations = _inspect_database(generation / "library.sqlite3")
            if restored_keys != set(manifest["covers"]) or restored_migrations != current_migrations:
                raise BackupError("Geri yüklenecek kayıtlar veya şema doğrulanamadı.")
            _sync_dir(covers)
            _sync_dir(generation)
            _sync_dir(generations)
            _activate(generation)
        except BaseException:
            shutil.rmtree(generation)
            raise
        for old in generations.iterdir():
            if old not in {current, generation} and old.is_dir():
                with contextlib.suppress(OSError):
                    shutil.rmtree(old)
        return safety


def import_bundle(bundle_path):
    with file_lock("backup", exclusive=True):
        metadata = _verify_bundle(bundle_path)
        if not isinstance(metadata, dict) or not ARCHIVE_ID.fullmatch(str(metadata.get("id", ""))):
            raise BackupError("Arşiv kimliği geçersiz.")
        snapshots = settings.BACKUP_ROOT / "snapshots"
        identifier = metadata["id"]
        if (snapshots / identifier).exists():
            local, _ = _verify(snapshots / identifier)
            if local["database"] != metadata.get("database") or local["covers"] != metadata.get("covers"):
                raise BackupError("Aynı kimlikle farklı bir yedek mevcut.")
            return local
        with tempfile.TemporaryDirectory(prefix=".import-", dir=snapshots) as directory:
            staged = Path(directory) / identifier
            staged.mkdir(mode=0o700)
            with zipfile.ZipFile(bundle_path) as bundle:
                with bundle.open("library.sqlite3") as src, (staged / "library.sqlite3").open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                for key in metadata["covers"]:
                    if not isinstance(key, str) or not COVER_KEY.fullmatch(key):
                        raise BackupError("Arşivde geçersiz kapak adı var.")
                    name = f"{key}.webp"
                    obj = settings.BACKUP_ROOT / "objects" / name
                    if not obj.exists() or _checksum(obj) != key:
                        with bundle.open(f"covers/{name}") as src, (staged / name).open("wb") as dst:
                            shutil.copyfileobj(src, dst)
                        os.replace(staged / name, obj)
            metadata["kind"] = "Harici"
            _write_json(staged / "manifest.json", metadata)
            _verify(staged)
            os.replace(staged, snapshots / identifier)
            _sync_dir(snapshots)
            return metadata
