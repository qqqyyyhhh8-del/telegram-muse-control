#!/usr/bin/env python3
"""Opt-in text chat and a bounded A -> B relay. Never use DM history here."""

import json
from pathlib import Path
import re
import secrets
import sys
import time

import bridge_queue as queue
from state_io import locked, read, write
from telegram import call

STATE = Path.home() / 'hooks/state/telegram-inbox'
BOT = r'[a-zA-Z0-9_]{5,32}'
COMMAND = re.compile(rf'/(group_on|group_off|peer|ask|duo|relay)@({BOT})(?:\s+(.+))?', re.S | re.I)
PLAIN_MENTION = re.compile(r'(?<![a-zA-Z0-9_@])@[a-zA-Z0-9_]{1,32}(?![a-zA-Z0-9_])')
MAX_AGE = 900


class CommandError(Exception):
    pass


def request(api, method, params=None):
    try:
        response = api(method, params, timeout=12)
        if response.get('ok'):
            return response['result']
    except Exception as exc:
        raise CommandError(method) from exc
    raise CommandError(method)


def configure(state, chat, command, target, arg, api):
    me = request(api, 'getMe')
    if me['username'].lower() != target:
        return
    path = state / 'groups.json'
    with locked(state, 'groups.lock'):
        groups = read(path)
        key = str(chat)
        if command == 'group_off':
            groups.pop(key, None)
            answer = '本群对话已关闭。'
        elif command == 'group_on' and arg and not re.fullmatch(r'@?[a-zA-Z0-9_]{1,32}', arg):
            answer = f'简称只能含英文字母、数字和下划线。用法 /group_on@{target} taffy'
        elif command == 'group_on':
            if groups.get(key, {}).get('id') != me['id']:
                groups[key] = {'id': me['id'], 'generation': secrets.token_hex(8)}
            room = groups[key]
            room['name'] = target
            if arg:
                alias = arg.removeprefix('@').lower()
                if alias == target:
                    room.pop('alias', None)
                else:
                    room['alias'] = alias
            answer = f'本群已开启。在消息里提及 @{target} 或直接回复我就行。单独 @ 我也会回。'
            if room.get('alias'):
                answer += f" 也可以用 @{room['alias']} 开头。"
            if not me.get('can_read_all_group_messages'):
                answer += f' 若群隐私模式拦截普通消息，发 /ask@{target} 加问题。'
        elif key not in groups:
            answer = f'请先发送 /group_on@{target}'
        elif arg.lower() == 'off':
            groups[key].pop('peer', None)
            answer = '本群 Bot 互聊已关闭。'
        else:
            match = re.fullmatch(rf'([1-9]\d{{0,18}})\s+@({BOT})', arg)
            if not match or int(match[1]) == me['id'] or match[2].lower() == target:
                answer = f'用法 /peer@{target} 对方Bot数字ID @对方Bot用户名'
            else:
                groups[key]['peer'] = {'id': int(match[1]), 'name': match[2].lower()}
                answer = f'已指定 @{match[2]}。双方设置后，发 /duo@{target} 加话题。'
        write(path, groups)
    request(api, 'sendMessage', {'chat_id': chat, 'text': answer})


def mention_spans(text, entities):
    """Yield Python text ranges and, for text_mention, the explicit user ID."""
    if not entities:
        for match in PLAIN_MENTION.finditer(text):
            yield match.start(), match.end(), None
        return

    # Offsets refer to the original, untrimmed text in UTF-16 code units.
    positions = {0: 0}
    units = 0
    for index, char in enumerate(text, 1):
        units += 2 if ord(char) > 0xffff else 1
        positions[units] = index
    for entity in entities:
        if not isinstance(entity, dict) or entity.get('type') not in ('mention', 'text_mention'):
            continue
        offset, length = entity.get('offset'), entity.get('length')
        if type(offset) is not int or type(length) is not int or length <= 0:
            continue
        start, end = positions.get(offset), positions.get(offset + length)
        if start is None or end is None:
            continue
        user_id = None
        if entity['type'] == 'text_mention':
            user = entity.get('user')
            if not isinstance(user, dict) or type(user.get('id')) is not int:
                continue
            user_id = user['id']
        yield start, end, user_id


def mentioned_text(text, entities, room, *, from_bot=False):
    """Remove only our mentions. A peer must use a native mention, never an alias."""
    if from_bot and not entities:
        return None
    spans = []
    for start, end, user_id in mention_spans(text, entities):
        if user_id is not None:
            ours = user_id == room['id']
        else:
            tag = text[start:end].lower()
            ours = tag == '@' + room['name']
            if not from_bot and room.get('alias') and not text[:start].strip():
                ours = ours or tag == '@' + room['alias']
        if ours:
            spans.append((start, end))
    if not spans:
        return None
    for start, end in sorted(set(spans), reverse=True):
        text = text[:start] + text[end:]
    return text.strip() or '（对方只提及了你，请简短地打个招呼。）'


def receive(state, bound, uid, msg, api):
    state = Path(state)
    chat = msg['chat'].get('id')
    sender = msg.get('from') or {}
    caption = msg.get('text') is None
    raw = msg.get('caption') if caption else msg.get('text')
    entities = msg.get('caption_entities' if caption else 'entities')
    if (not isinstance(chat, int) or chat >= 0 or not sender.get('id')
            or not msg.get('message_id') or msg.get('sender_chat')
            or not isinstance(raw, str) or not raw.strip()):
        return
    text = raw.strip()
    match = None if caption else COMMAND.fullmatch(text)
    command, target, arg = ('', '', '')
    if match:
        command, target = match[1].lower(), match[2].lower()
        arg = (match[3] or '').strip()
    if command in ('group_on', 'group_off', 'peer'):
        if not sender.get('is_bot') and sender['id'] == bound['from_id']:
            configure(state, chat, command, target, arg, api)
        return
    room = read(state / 'groups.json').get(str(chat))
    if (not isinstance(room, dict) or sender['id'] == room.get('id')
            or (target and target != room['name'])):
        return
    peer = room.get('peer') or {}
    if not isinstance(peer, dict):
        return
    reply = msg.get('reply_to_message') or {}
    reply_author = reply.get('from') or {}
    if sender.get('is_bot'):
        if (sender['id'] != peer.get('id') or
                (sender.get('username') or '').lower() != peer.get('name')):
            return
        if not command and not text.startswith('/') and not reply_author.get('is_bot'):
            arg = mentioned_text(raw, entities, room, from_bot=True)
            command = 'relay'
        if command != 'relay':
            return
    elif command == 'relay':
        return
    elif command == 'duo':
        if not peer:
            return
    elif not command:
        if text.startswith('/'):
            return
        arg = mentioned_text(raw, entities, room)
        if arg is None:
            if caption or text.startswith('@') or reply_author.get('id') != room['id']:
                return
            arg = text
            if reply.get('text'):
                arg = f"上条公开回复：{reply['text'][:700]}\n追问：{arg}"
        command = 'ask'
    if not arg:
        return
    now = int(time.time())
    directory = state / 'groups'
    entry = {'update_id': uid, 'chat': chat, 'message': msg['message_id'],
             'thread': msg.get('message_thread_id') if msg.get('is_topic_message') else None,
             'mode': command, 'text': arg[:1800], 'queued_at': now,
             'generation': room['generation'], 'peer': peer if command != 'ask' else None}
    with locked(directory, 'rate.lock'):
        recent = read(directory / 'rate.json')
        recent = {k: v for k, v in recent.items() if now - v < 60}
        key = f'{chat}:{sender["id"]}:'
        if (any(k.startswith(key) and now - v < (15 if sender.get('is_bot') else 3)
                for k, v in recent.items()) or len(recent) >= 40
                or sum(k.startswith(f'{chat}:') for k in recent) >= 12):
            return
        if queue.append_inbox(directory, [entry]):
            recent[key + str(uid)] = now
            write(directory / 'rate.json', recent)


def allowed(state, entry):
    room = read(state / 'groups.json').get(str(entry['chat']))
    return bool(room and room['generation'] == entry['generation']
                and (entry['mode'] == 'ask' or room.get('peer') == entry['peer'])
                and time.time() - entry['queued_at'] < MAX_AGE)


def tick(state):
    directory = state / 'groups'
    if not directory.exists():
        return {'decision': 'silent'}
    queue.recover(directory)
    status = queue.status(directory)
    return {'decision': 'wake' if status['backlog'] and not status['active_claim'] else 'silent'}


def claim(state):
    directory = state / 'groups'
    while True:
        entries = queue.claim(directory, limit=1)
        if not entries:
            return {}
        entry = entries[0]
        if allowed(state, entry):
            return {k: entry[k] for k in ('update_id', 'text', 'mode')}
        queue.complete(directory, [entry['update_id']])


def finish(state, payload, api):
    """Recipient, topic, bot handoff and depth come only from the original claim."""
    directory = state / 'groups'
    uid = payload['update_id']
    text = payload['text'].strip()
    if not text or not isinstance(uid, int):
        raise ValueError('invalid reply')
    with locked(directory, 'finish.lock'):
        active, _ = queue._read(directory, 'claimed.jsonl')
        entry = next((e for e in active if e['update_id'] == uid and
                      e.get('_lease', {}).get('state') == 'active'), None)
        if not entry or uid in queue._done_ids(directory):
            return {'sent': False}
        with locked(state, 'groups.lock'):
            if not allowed(state, entry):
                queue.complete(directory, [uid])
                return {'sent': False}
            # Generated content cannot create a new command. Only duo's first leg
            # can issue /relay. A relay response is always terminal plain text.
            text = re.sub(r'(?<!\w)/(?=\w)', '／', text[:1500])
            if entry['mode'] == 'duo':
                text = f"/relay@{entry['peer']['name']} {entry['text'][:400]}\n我的看法：{text}"
            elif entry['mode'] == 'relay':
                # A terminal reply must not ping the other bot back.
                text = re.sub(rf"@(?={re.escape(entry['peer']['name'])}(?![a-zA-Z0-9_]))",
                              '＠', text, flags=re.I)
            params = {'chat_id': entry['chat'], 'text': text,
                      'reply_parameters': {'message_id': entry['message']},
                      'link_preview_options': {'is_disabled': True}}
            if entry['thread']:
                params['message_thread_id'] = entry['thread']
            try:
                request(api, 'sendMessage', params)
            except CommandError:
                queue.fail(directory, [uid])
                raise
            queue.complete(directory, [uid])
            return {'sent': True}


def main():
    mode = sys.argv[1]
    if mode == 'tick':
        result = tick(STATE)
    elif mode == 'claim':
        result = claim(STATE)
    elif mode == 'finish':
        result = finish(STATE, json.load(sys.stdin), call)
    elif mode == 'fail':
        result = queue.fail(STATE / 'groups', [json.load(sys.stdin)['update_id']])
    else:
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'error': type(exc).__name__}))
        sys.exit(1)
