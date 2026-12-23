"""Dropbox falso (sobre una carpeta local) para probar la integración sin credenciales."""
import shutil
from pathlib import Path
from types import SimpleNamespace

from dropbox.exceptions import ApiError
from dropbox.files import FileMetadata, FolderMetadata


class FakeDropbox:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, path):
        return self.root / path.lstrip("/")

    def _err(self):
        return ApiError("x", SimpleNamespace(), "not_found", None)

    def files_list_folder(self, path, recursive=False, limit=None, shared_link=None):
        base = self._p(path)
        it = base.rglob("*") if recursive else base.iterdir()
        out = []
        for p in sorted(it):
            rel = "/" + str(p.relative_to(self.root))
            if p.is_dir():
                out.append(FolderMetadata(name=p.name, path_display=rel, path_lower=rel.lower(), id="id:" + rel))
            else:
                out.append(FileMetadata(name=p.name, path_display=rel, path_lower=rel.lower(), id="id:" + rel,
                                        size=p.stat().st_size, client_modified=__import__("datetime").datetime(2026, 1, 1),
                                        server_modified=__import__("datetime").datetime(2026, 1, 1), rev="0123456789"))
        return SimpleNamespace(entries=out, has_more=False, cursor=None)

    def files_download_to_file(self, local, path):
        if not self._p(path).exists():
            raise self._err()
        shutil.copy2(self._p(path), local)

    def files_upload(self, data, path, mode=None, mute=True):
        self._p(path).parent.mkdir(parents=True, exist_ok=True)
        self._p(path).write_bytes(data)

    def files_get_metadata(self, path):
        if not self._p(path).exists():
            raise self._err()
        return True

    def files_copy_v2(self, src, dst, autorename=False):
        self._p(dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self._p(src), self._p(dst))

    def files_delete_v2(self, path):
        self._p(path).unlink()
