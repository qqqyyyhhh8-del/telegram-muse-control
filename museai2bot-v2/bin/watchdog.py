#!/usr/bin/env python3
"""Local-only bridge monitor. No Telegram requests or model calls here."""

import json
from pathlib import Path
import secrets
import sys
import time

from state_io import locked, read, write

HOME = Path.home()
STATE = HOME / 'hooks/state/telegram-inbox'
MONITOR = HOME / 'hooks/state/telegram-watchdog'
STALE = 300
STUCK = 900
LABELS = {
    'poll': '超过五分钟没有收到轮询结果，请检查收件 Hook 和 Python 环境',
    'network': '连续多次无法连接 Telegram，请检查网络和 Telegram 服务',
    'auth': 'Telegram 拒绝了凭证，请检查 Muse 的 Telegram 连接',
    'conflict': 'Telegram 轮询冲突，请检查重复运行的 Bot 或 Webhook',
    'limit': 'Telegram 持续限流，请降低请求频率',
    'hook': '收件 Hook 缺失、已停用或脚本不可用',
    'binding': '配对文件缺失或异常，请检查绑定，勿直接重置',
    'config': '语音设置、消息进度或共享笔记异常，请检查持久化目录',
    'queue': '私聊消息积压超过十五分钟或队列损坏',
    'groups': '群聊队列、配置或群聊 Hook 异常',
    'heartbeat': '轮询心跳文件损坏',
    'monitor': '监控状态文件损坏，已隔离旧文件，请检查磁盘',
}
POLL_ERRORS = {'network', 'auth', 'conflict', 'limit'}


def error_class(code):
    return {401: 'auth', 403: 'auth', 404: 'auth', 409: 'conflict',
            429: 'limit'}.get(code, 'network')


def heartbeat(state, error=None):
    # poll.lock serializes the writer. Empty successful polls count too.
    path = Path(state) / 'heartbeat.json'
    now = int(time.time())
    record = {'at': now, 'last_ok': now, 'failures': 0}
    if error:
        try:
            prev = read(path)
            record.update(error=error, last_ok=int(prev.get('last_ok', 0)),
                          failures=int(prev.get('failures', 0)) + 1)
        except (ValueError, TypeError):
            record.update(error=error, last_ok=0, failures=1)
    write(path, record)


def hook_enabled(name):
    try:
        config = read(HOME / 'hooks/definitions' / (name + '.json'))
        return (config.get('enabled') is True and
                Path(config['script_path']).expanduser().is_file())
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return False


def queue_problem(directory, now):
    for name in ('inbox.jsonl', 'claimed.jsonl'):
        try:
            with (directory / name).open(encoding='utf-8') as records:
                for line in records:
                    if line.strip():
                        item = json.loads(line)
                        if now - int(item['queued_at']) >= STUCK:
                            return True
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, KeyError):
            return True
    return False


def inspect(now):
    errors = set()
    if not hook_enabled('telegram-inbox'):
        errors.add('hook')
    try:
        hb = read(STATE / 'heartbeat.json')
        if not hb or now - int(hb.get('at', 0)) >= STALE:
            if 'hook' not in errors:
                errors.add('poll')
        elif hb.get('error') in POLL_ERRORS:
            if hb['error'] in ('auth', 'conflict') or int(hb['failures']) >= 3:
                errors.add(hb['error'])
    except (ValueError, OSError, TypeError, KeyError):
        errors.add('heartbeat')
    try:
        pairing = read(STATE / 'pairing.json')
        owner = pairing.get('bound') or {}
        if not (isinstance(owner, dict) and owner.get('chat_id') and owner.get('from_id')):
            if not pairing.get('code_hash') or pairing.get('used') or now >= int(pairing['expires_at']):
                errors.add('binding')
    except (ValueError, OSError, TypeError, KeyError):
        errors.add('binding')
    try:
        offset = STATE / 'offset'
        if (not isinstance(read(STATE / 'settings.json').get('voice'), bool)
                or not (HOME / 'workspace/museai2bot/shared-notes.md').is_file()
                or (offset.exists() and int(offset.read_text()) < 0)):
            errors.add('config')
    except (ValueError, OSError, TypeError):
        errors.add('config')
    if queue_problem(STATE, now):
        errors.add('queue')
    try:
        rooms = read(STATE / 'groups.json')
        if rooms and (not hook_enabled('telegram-groups') or queue_problem(STATE / 'groups', now)
                      or any(not isinstance(r, dict) or not r.get('generation') or not r.get('id')
                             or not r.get('name') for r in rooms.values())):
            errors.add('groups')
    except (ValueError, OSError):
        errors.add('groups')
    return errors


def check(now, errors, dry=False):
    """One ticket per new incident. Main worker claims it before notifying."""
    path = MONITOR / 'incidents.json'
    with locked(MONITOR, 'watchdog.lock'):
        try:
            old = read(path)
            if not all(isinstance(i, dict) and i.get('ticket') and isinstance(i.get('since'), int)
                       and isinstance(i.get('attempts'), int) for i in old.values()):
                raise ValueError('invalid incident')
        except ValueError:
            if not dry:
                path.replace(MONITOR / f'incidents-corrupt-{now}.json')
            old = {}
            errors = errors | {'monitor'}
        active, alerts = {}, []
        for code in sorted(errors):
            item = old.get(code) or {'since': now, 'attempts': 0}
            item['last_seen'] = now
            # A dispatched wake is sticky, even after a VM restart. Only an
            # explicit delivery failure opens the same incident for retry.
            if not item.get('dispatched') and now >= item.get('retry_at', 0):
                item.update(ticket=secrets.token_hex(10), attempts=item['attempts'] + 1,
                            dispatched=True)
                alerts.append({'ticket': item['ticket'], 'code': code,
                               'since': item['since'], 'reason': LABELS[code]})
            active[code] = item
        if not dry:
            write(path, active)
        return {'decision': 'wake' if alerts and not dry else 'silent',
                'alerts': alerts, 'active': len(active)}


def delivery(action, tickets, now):
    path = MONITOR / 'incidents.json'
    with locked(MONITOR, 'watchdog.lock'):
        data = read(path)
        confirmed = []
        for code, item in data.items():
            if item['ticket'] not in tickets or item.get('sent'):
                continue
            if action == 'claim' and item.get('dispatched') and not item.get('claimed'):
                item['claimed'] = now
            elif action == 'ack' and item.get('claimed'):
                item['sent'] = now
            elif action == 'retry' and item.get('dispatched'):
                item.pop('claimed', None)
                item.pop('dispatched')
                item['retry_at'] = now + min(3600, 300 * 2 ** min(4, item['attempts'] - 1))
                item['ticket'] = secrets.token_hex(10)
            else:
                continue
            confirmed.append(code)
        write(path, data)
        return {'confirmed': confirmed}


def main():
    now = int(time.time())
    args = sys.argv[1:]
    if not args or args == ['--dry-run']:
        result = check(now, inspect(now), dry=bool(args))
    elif args == ['retry-batch']:
        result = delivery('retry', {a['ticket'] for a in json.load(sys.stdin)['alerts']}, now)
    elif len(args) > 1 and args[0] in ('claim', 'ack', 'retry'):
        result = delivery(args[0], set(args[1:]), now)
    else:
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
