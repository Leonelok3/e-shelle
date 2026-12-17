"""Root-owned local archive. Only the dump process runs under the application account."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path("/var/backups/eshelle-daily")
KEY = Path("/etc/eshelle/backup.key")
APP = Path("/home/eshelle/app")
BLOCK = 1024 * 1024


def encrypt(source, output, key):
    nonce = os.urandom(12)
    stream = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    checksum = hashlib.sha256()
    output.write(b"ESH1" + nonce)
    while data := source.read(BLOCK):
        checksum.update(data)
        output.write(stream.update(data))
    output.write(stream.finalize() + stream.tag)
    output.flush()
    os.fsync(output.fileno())
    return checksum.digest()


def verify(path, key, output=None):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        if source.read(4) != b"ESH1":
            raise ValueError("Archive inconnue")
        nonce = source.read(12)
        size = source.seek(-16, 2) - 16
        stream = Cipher(algorithms.AES(key), modes.GCM(nonce, source.read(16))).decryptor()
        source.seek(16)
        if size <= 0:
            raise ValueError("Archive vide")
        while size:
            chunk = source.read(min(size, BLOCK))
            if not chunk:
                raise ValueError("Archive incomplete")
            size -= len(chunk)
            data = stream.update(chunk)
            checksum.update(data)
            if output:
                output.write(data)
        stream.finalize()
    return checksum.digest()


def archives():
    return sorted(ROOT.glob("database-????????T??????Z.gcm"))


def backup():
    if not KEY.exists():
        if archives():
            raise RuntimeError("Cle de sauvegarde manquante")
        with KEY.open("xb") as file:
            file.write(os.urandom(32))
            file.flush()
            os.fsync(file.fileno())
    key = KEY.read_bytes()
    name = time.strftime("database-%Y%m%dT%H%M%SZ.gcm", time.gmtime())
    with tempfile.TemporaryDirectory(dir="/var/backups") as tmp, tempfile.TemporaryDirectory(dir=ROOT) as work:
        shutil.chown(tmp, user="eshelle")
        run = ["runuser", "-u", "eshelle", "--"]
        subprocess.run(run + [APP / ".venv/bin/python", "deploy/backup_studio_database.py", tmp],
                       check=True, cwd=APP, stdout=subprocess.DEVNULL)
        encrypted = Path(work) / name
        with subprocess.Popen(run + ["cat", "--", Path(tmp) / "database.dump"], stdout=subprocess.PIPE) as proc:
            with encrypted.open("xb") as file:
                checksum = encrypt(proc.stdout, file, key)
            if proc.wait() != 0:
                raise RuntimeError("Lecture impossible")
        if verify(encrypted, key) != checksum:
            raise RuntimeError("Verification impossible")
        encrypted.rename(ROOT / name)
    for old in archives()[:-7]:
        old.unlink()
    print("Archive locale chiffree et verifiee", name)


def monitor():
    subprocess.run(["systemctl", "is-active", "--quiet", "eshelle-backup.timer"], check=True)
    for service in ("eshelle", "eshelle-celery", "eshelle-celerybeat", "eshelle-whatsapp-voice"):
        subprocess.run(["systemctl", "is-active", "--quiet", service + ".service"], check=True)
    subprocess.run(["curl", "-fsS", "--max-time", "15", "-o", "/dev/null", "https://e-shelle.com/"], check=True)
    if not archives() or not KEY.is_file() or time.time() - archives()[-1].stat().st_mtime > 27 * 3600:
        raise RuntimeError("Sauvegarde absente ou trop ancienne")
    if Path("/etc/systemd/system/eshelle-drill.timer").exists():
        subprocess.run(["systemctl", "is-active", "--quiet", "eshelle-drill.timer"], check=True)
        marker = ROOT / "restore-ok"
        if not marker.exists() or time.time() - marker.stat().st_mtime > 8 * 86400:
            raise RuntimeError("Exercice de restauration absent ou trop ancien")
    if shutil.disk_usage(ROOT).free < 1024**3:
        raise RuntimeError("Espace disque insuffisant")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["backup"]:
        backup()
    elif sys.argv[1:] == ["monitor"]:
        monitor()
    elif len(sys.argv) == 4 and sys.argv[1] == "restore-copy":
        # No database connection. Publish plaintext only after authentication.
        target = Path(sys.argv[3])
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            copy = Path(tmp) / "database.dump"
            with copy.open("xb") as output:
                verify(Path(sys.argv[2]), KEY.read_bytes(), output)
            os.link(copy, target)
    else:
        raise SystemExit("backup | monitor | restore-copy ARCHIVE NEW_PATH")
