"""Create an optional small onedir update, guarded by exact dependency hashes."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def make_update(dist, output, script):
    exe = dist / 'BatteryStrip.exe'
    internal = dist / '_internal'
    if not exe.is_file() or not internal.is_dir():
        raise FileNotFoundError('onedir executable or dependencies missing')
    files = {p.relative_to(internal).as_posix(): digest(p) for p in sorted(internal.rglob('*')) if p.is_file()}
    if not files:
        raise ValueError('empty dependency manifest')
    manifest = {'exe_sha256': digest(exe), 'internal': files}
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, 'w', compression=ZIP_DEFLATED, compresslevel=9) as z:
        z.write(exe, 'BatteryStrip.exe')
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=True, indent=2))
        z.write(script, 'update-onedir.ps1')
    return len(files)


if __name__ == '__main__':
    count = make_update(ROOT / 'dist' / 'onedir' / 'BatteryStrip', ROOT / 'release' / 'BatteryStrip-onedir-exe-update.zip', ROOT / 'update-onedir.ps1')
    print(f'EXE-only update built with {count} dependency hashes.')
