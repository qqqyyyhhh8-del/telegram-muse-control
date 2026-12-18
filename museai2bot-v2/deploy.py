#!/usr/bin/env python3
"""Stage connector, scripts and hook definitions. Registration uses Muse tools."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
WORK = HOME / 'workspace/museai2bot'
CONNECTOR = HOME / 'workspace/custom-connectors/custom.telegram'
HOOKS = ('telegram-inbox', 'telegram-groups', 'telegram-watchdog')


def stage(bot):
    files = {}
    for source in sorted((ROOT / 'bin').glob('*.py')):
        compile(source.read_bytes(), source.name, 'exec')
        files[CONNECTOR / 'bin' / source.name] = source.read_bytes()
    for name in ('connector.yaml', 'CONNECTOR.md'):
        files[CONNECTOR / name] = (ROOT / 'connector' / name).read_bytes()
    for name in HOOKS:
        script = ROOT / 'hooks' / (name + '.sh')
        subprocess.run(['bash', '-n', str(script)], check=True)
        config = json.loads(script.with_suffix('.json').read_text(encoding='utf-8'))
        config['prompt'] = config['prompt'].replace('<bot_username>', '@' + bot).replace(
            '/home/hatch/', str(HOME) + '/')
        config['script_path'] = str(HOME / 'hooks/scripts' / script.name)
        files[Path(config['script_path'])] = script.read_bytes()
        files[WORK / 'definitions' / (name + '.json')] = json.dumps(
            config, indent=2, ensure_ascii=False).encode('utf-8')
    return files


def install(bot):
    os.umask(0o077)
    files = stage(bot)
    changed = {p: data for p, data in files.items() if not p.exists() or p.read_bytes() != data}
    backup = WORK / 'backups' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    previous = {}
    for path in changed:
        if path.is_symlink():
            raise ValueError('refusing to replace a symlink')
        if path.exists():
            saved = backup / path.relative_to(HOME)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
            previous[path] = saved
    installed = []
    try:
        for path, data in changed.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                temp.write(data)
            os.replace(temp.name, path)
            installed.append(path)
        for path in files:
            if path.suffix == '.sh':
                path.chmod(0o700)
        run = subprocess.run([sys.executable, str(CONNECTOR / 'bin/install.py')],
                             capture_output=True, check=True, timeout=60)
        result = json.loads(run.stdout)
    except Exception:
        for path in reversed(installed):
            if path in previous:
                shutil.copy2(previous[path], path)
            else:
                path.unlink(missing_ok=True)
        raise
    return {'prepared': True, 'bound': result.get('bound', False),
            'changed': len(changed), 'backup': str(backup) if previous else None,
            'definitions_to_register': str(WORK / 'definitions'),
            'registered_by_this_script': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bot', required=True, help='public Telegram bot username from getMe')
    args = parser.parse_args()
    username = args.bot.removeprefix('@')
    if not re.fullmatch(r'[A-Za-z0-9_]{5,32}', username):
        parser.error('expected the public bot username, never a token')
    print(json.dumps(install(username), ensure_ascii=False))
