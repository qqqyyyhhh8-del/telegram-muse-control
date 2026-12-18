"""Validate and apply a source-only Muse ZIP as a reviewable Git patch."""

import argparse
import difflib
import hashlib
import io
from pathlib import Path
import re
import stat
import subprocess
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_PATHS = ('bin', 'connector', 'docs', 'hooks', 'tests', 'deploy.py', 'DEPLOY.md',
                 'Muse一键部署提示词.txt', 'shared-notes.template.md')
SOURCE = re.compile(r'(?:shared-notes\.template\.md|deploy\.py|DEPLOY\.md|Muse一键部署提示词\.txt|(?:bin|hooks|tests|docs|connector)/[a-zA-Z0-9_-]+\.(?:py|sh|yaml|md|json|txt))')
FORBIDDEN = re.compile(r'\d{6,}:[\w-]{25,}|hsurr:[\w-]{10,}|-----BEGIN .*PRIVATE KEY|(?:gh[pousr]_|github_pat_)\w{20,}|"(?:code_hash|bound_at|chat_id|from_id)"\s*:\s*"?\d{7,}')


def git(*args, data=None):
    return subprocess.run(['git', *args], cwd=ROOT, input=data, check=True,
                          stdout=subprocess.PIPE).stdout.strip()


def build_patch(path, digest):
    if path.stat().st_size > 4_000_000:
        raise ValueError('Oversized archive')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError('SHA256 mismatch')
    patches = []
    seen = set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(m.file_size for m in archive.infolist()) > 8_000_000:
            raise ValueError('Expanded archive too large')
        for member in archive.infolist():
            if member.is_dir():
                continue
            prefix, _, relative = member.filename.partition('/')
            if (prefix != path.stem or not SOURCE.fullmatch(relative)
                    or relative.lower() in seen or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError('Unexpected ZIP entry')
            seen.add(relative.lower())
            target = ROOT / relative
            if target.resolve() != target or not target.resolve().is_relative_to(ROOT):
                raise ValueError('Refusing linked destination')
            new = archive.read(member).decode('utf-8').replace('\r\n', '\n')
            if FORBIDDEN.search(new) or '\0' in new:
                raise ValueError(f'Review sensitive or binary content in {relative}')
            name = target.relative_to(ROOT).as_posix()
            old = target.read_text(encoding='utf-8') if target.exists() else ''
            if new == old:
                continue
            print('update' if target.exists() else 'add', name)
            if not new.endswith('\n') or (old and not old.endswith('\n')):
                raise ValueError(f'Check final newline in {relative}')
            patches.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                          'a/' + name if target.exists() else '/dev/null', 'b/' + name))
    previous = {p.decode().lower() for p in
                git('ls-files', '-z', '--', *PACKAGE_PATHS).split(b'\0') if p}
    missing = previous - seen
    # v2.3 renamed queue.py so Python can import its own queue module.
    if missing == {'bin/queue.py'} and 'bin/bridge_queue.py' in seen:
        legacy = ROOT / 'bin' / 'queue.py'
        patches.extend(difflib.unified_diff(legacy.read_text(encoding='utf-8').splitlines(True),
                       [], 'a/' + legacy.relative_to(ROOT).as_posix(), '/dev/null'))
    elif missing:
        raise ValueError('Archive omits tracked files, review manually: ' + str(missing))
    return ''.join(patches).encode('utf-8')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('archive', type=Path)
    cli.add_argument('sha256')
    cli.add_argument('--apply', action='store_true')
    args = cli.parse_args()
    if git('branch', '--show-current') != b'dev' or git('status', '--porcelain', '--', *PACKAGE_PATHS):
        cli.error('Switch to dev and commit pending bridge changes first')
    patch = build_patch(args.archive, args.sha256)
    if patch:
        git('apply', '--check', '-', data=patch)
        if args.apply:
            git('apply', '-', data=patch)
    else:
        print('Already matches archive')
