#!/usr/bin/env python3
"""Safe SQLite online backup + non-secret config snapshot for RK3566.
Uses sqlite3.Connection.backup() so WAL databases remain consistent without stopping services.
Does NOT copy /etc/twilight/env or /etc/cloudflared/token.
"""
import argparse
import contextlib
import datetime
import os
import shutil
import sqlite3
import sys

DEFAULT_DEST = "/var/backups/twilight"
DEFAULT_KEEP = 4
DEFAULT_DBS = [
    ("/var/lib/twilight/comments.db", "comments.db"),
    ("/var/lib/twilight/news.db", "news.db"),
    ("/var/lib/navidrome/navidrome.db", "navidrome.db"),
]
DEFAULT_FILES = [
    ("/opt/twilight/twilight_api.py", "twilight_api.py"),
    ("/etc/nginx/sites-available/twilight", "twilight.nginx"),
    ("/etc/nginx/snippets/security-headers.conf", "security-headers.conf"),
    ("/etc/nginx/snippets/music-security-headers.conf", "music-security-headers.conf"),
    ("/etc/navidrome/navidrome.toml", "navidrome.toml"),
    ("/var/www/twilight-music/music.css", "music.css"),
]


def _create_private_file(path: str) -> None:
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_TRUNC, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)


def backup_sqlite(src_path: str, dst_path: str) -> None:
    _create_private_file(dst_path)
    with contextlib.closing(sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=10.0)) as src:
        with contextlib.closing(sqlite3.connect(dst_path)) as dst:
            src.backup(dst)
            check = dst.execute("PRAGMA quick_check").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise RuntimeError(f"SQLite backup integrity check failed for {src_path}: {check}")
    os.chmod(dst_path, 0o600)


def run_backup(dest_root: str, keep: int, dbs=None, files=None) -> str:
    dbs = DEFAULT_DBS if dbs is None else dbs
    files = DEFAULT_FILES if files is None else files
    os.makedirs(dest_root, mode=0o700, exist_ok=True)
    os.chmod(dest_root, 0o700)

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    snap_dir = os.path.join(dest_root, stamp)
    suffix = 1
    while os.path.exists(snap_dir):
        snap_dir = os.path.join(dest_root, f"{stamp}-{suffix}")
        suffix += 1
    os.makedirs(snap_dir, mode=0o700)

    copied = 0
    for src, name in dbs:
        if os.path.isfile(src):
            backup_sqlite(src, os.path.join(snap_dir, name))
            copied += 1
        else:
            sys.stderr.write(f"[backup] skip missing db: {src}\n")

    for src, name in files:
        if os.path.isfile(src):
            dst = os.path.join(snap_dir, name)
            _create_private_file(dst)
            shutil.copyfile(src, dst)
            st = os.stat(src)
            os.utime(dst, (st.st_atime, st.st_mtime))
            os.chmod(dst, 0o600)
            copied += 1
        else:
            sys.stderr.write(f"[backup] skip missing file: {src}\n")

    if copied == 0:
        shutil.rmtree(snap_dir, ignore_errors=True)
        raise RuntimeError("No source databases or config files were found to back up.")

    # Retain only the newest `keep` snapshot directories
    snaps = sorted(
        d for d in os.listdir(dest_root)
        if os.path.isdir(os.path.join(dest_root, d))
    )
    if keep > 0 and len(snaps) > keep:
        for old in snaps[:-keep]:
            shutil.rmtree(os.path.join(dest_root, old), ignore_errors=True)

    return snap_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up Twilight SQLite DBs and configs.")
    parser.add_argument("--dest", default=DEFAULT_DEST, help="Backup root directory")
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP, help="Number of snapshots to retain")
    args = parser.parse_args()
    snap = run_backup(args.dest, args.keep)
    print(f"[backup] created snapshot: {snap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
