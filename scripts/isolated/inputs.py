"""Build a bounded, regular-file-only snapshot before starting Docker."""
import io
import os
from pathlib import Path
import stat
import tarfile

LIMIT = 64 * 1024 * 1024
SKIP = {"node_modules", "venv", "__pycache__", "target", "dist"}
SENSITIVE = {"id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", "credentials", "credentials.json",
             "auth.json", "secrets.json", "kubeconfig", "netrc"}
SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".jks", ".keystore", ".ppk"}


def snapshot(root: Path, folders):
    out = io.BytesIO()
    remaining = LIMIT
    count = 0

    def add(path, dest):
        nonlocal remaining, count
        info = path.lstat()
        # Include Windows junctions and other reparse points in the refusal.
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"リンクは取り込めません {path!r}")
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(path.iterdir()):
                name = child.name.lower()
                if name.startswith(".") or name in SKIP:
                    continue
                if ":" in name or "\\" in name or any(ord(c) < 32 for c in name):
                    raise ValueError(f"非対応のファイル名 {child!r}")
                add(child, dest + "/" + child.name)
            return
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"単独の通常ファイルだけを指定してください {path!r}")
        if path.name.lower() in SENSITIVE or path.suffix.lower() in SUFFIXES:
            raise ValueError(f"認証情報の可能性があるため中止しました {path!r}")
        count += 1
        remaining -= info.st_size
        if remaining < 0 or count > 4096:
            raise ValueError("入力は合計 64 MiB、4096 ファイルまでです")
        entry = tarfile.TarInfo(dest)
        entry.size = info.st_size
        entry.mode = 0o700 if info.st_mode & 0o111 else 0o600
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                raise ValueError(f"取り込み中にファイルが変わりました {path!r}")
            archive.addfile(entry, source)

    if root.is_symlink() or getattr(root.lstat(), "st_file_attributes", 0) & 0x400:
        raise ValueError("workspace のリンクは使用できません")
    with tarfile.open(fileobj=out, mode="w") as archive:
        for folder in folders:
            if folder not in ("project", "skills"):
                raise ValueError("対象外のフォルダです")
            add(root / folder, folder)
    return out.getvalue()
