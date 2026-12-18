"""Offline integration tests. No bot credentials or real conversations."""

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import bridge_queue as q
import group_chat as groups
import poll
from state_io import read, write
import watchdog as wd


class Monitor(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.home = Path(box.name)
        self.state = self.home / 'hooks/state/telegram-inbox'
        self.monitor = self.home / 'hooks/state/telegram-watchdog'
        ctx = patch.multiple(wd, HOME=self.home, STATE=self.state, MONITOR=self.monitor)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.hook = self.home / 'hooks/definitions/telegram-inbox.json'
        write(self.hook, {'enabled': True, 'script_path': str(ROOT / 'hooks/telegram-inbox.sh')})
        write(self.state / 'settings.json', {'voice': True})
        write(self.state / 'pairing.json', {'bound': {'from_id': 9, 'chat_id': 9}})
        self.notes = self.home / 'workspace/museai2bot/shared-notes.md'
        self.notes.parent.mkdir(parents=True)
        self.notes.write_text('private-marker')
        self.now = int(time.time())
        wd.heartbeat(self.state)

    def test_healthy_and_stale(self):
        self.assertEqual(wd.inspect(self.now), set())
        self.assertEqual(wd.inspect(self.now + 301), {'poll'})
        self.assertEqual(wd.check(self.now, set())['decision'], 'silent')

    def test_disabled_no_double_alert(self):
        write(self.hook, {'enabled': False})
        self.assertEqual(wd.inspect(self.now + 400), {'hook'})

    def test_retry_threshold_and_recovery(self):
        for n in range(3):
            wd.heartbeat(self.state, 'network')
            self.assertEqual(wd.inspect(self.now), set() if n < 2 else {'network'})
        wd.heartbeat(self.state)
        self.assertFalse(wd.inspect(self.now))

    def test_dedup_across_restart_new_error_clear_and_relapse(self):
        a = wd.check(1000, {'network'})
        self.assertEqual(a['decision'], 'wake')
        self.assertEqual(wd.check(100000, {'network'})['decision'], 'silent')
        result = wd.check(100300, {'network', 'queue'})
        self.assertEqual([i['code'] for i in result['alerts']], ['queue'])
        self.assertEqual(wd.check(100600, {'queue'})['decision'], 'silent')
        b = wd.check(100900, {'queue', 'network'})
        self.assertEqual([i['code'] for i in b['alerts']], ['network'])
        self.assertNotEqual(a['alerts'][0]['ticket'], b['alerts'][0]['ticket'])
        self.assertNotIn('private-marker', json.dumps(b))

    def test_delivery_claim_failure_ack_and_stale_ticket(self):
        ticket = wd.check(1000, {'queue'})['alerts'][0]['ticket']
        self.assertEqual(wd.delivery('claim', [ticket], 1001)['confirmed'], ['queue'])
        self.assertFalse(wd.delivery('claim', [ticket], 1002)['confirmed'])
        wd.delivery('retry', [ticket], 1003)
        self.assertEqual(wd.check(1200, {'queue'})['decision'], 'silent')
        replacement = wd.check(1500, {'queue'})['alerts'][0]['ticket']
        self.assertFalse(wd.delivery('claim', [ticket], 1501)['confirmed'])
        wd.delivery('claim', [replacement], 1502)
        wd.delivery('ack', [replacement], 1503)
        self.assertFalse(wd.delivery('retry', [replacement], 1504)['confirmed'])
        self.assertEqual(wd.check(50000, {'queue'})['decision'], 'silent')
        wd.check(50001, set())
        self.assertFalse(wd.delivery('claim', [replacement], 50002)['confirmed'])

    def test_dry_run_does_not_consume_alert(self):
        self.assertEqual(wd.check(1000, {'auth'}, dry=True)['decision'], 'silent')
        self.assertFalse((self.monitor / 'incidents.json').exists())
        self.assertEqual(wd.check(1100, {'auth'})['decision'], 'wake')

    def test_broken_files_and_queue(self):
        (self.state / 'settings.json').write_text('{')
        (self.state / 'pairing.json').unlink()
        (self.state / 'heartbeat.json').write_text('[]')
        q.append_inbox(self.state, [{'update_id': 44, 'queued_at': self.now - 901}])
        self.assertEqual(wd.inspect(self.now), {'queue', 'binding', 'config', 'heartbeat'})
        q.claim(self.state)
        self.assertIn('queue', wd.inspect(self.now))

    def test_recovery_corrupt_monitor(self):
        self.monitor.mkdir(parents=True)
        (self.monitor / 'incidents.json').write_text('?!')
        self.assertEqual(wd.check(1000, set())['alerts'][0]['code'], 'monitor')
        self.assertTrue((self.monitor / 'incidents-corrupt-1000.json').is_file())

    def test_missing_group_worker(self):
        write(self.state / 'groups.json', {'-10': {'name': 'testbot'}})
        self.assertEqual(wd.inspect(self.now), {'groups'})


class Dialog(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.a = Path(box.name) / 'a'
        self.b = Path(box.name) / 'b'
        self.owner = {'from_id': 11, 'chat_id': 11}
        self.human = {'id': 22, 'is_bot': False}
        self.alpha = {'id': 51, 'username': 'AlphaBot', 'is_bot': True}
        self.beta = {'id': 52, 'username': 'BetaBot', 'is_bot': True}
        self.sent = []

    def api(self, method, params=None, **kw):
        if method == 'getMe':
            return {'ok': True, 'result': self.me}
        self.assertEqual(method, 'sendMessage')
        self.sent.append(params)
        return {'ok': True, 'result': {'message_id': 65}}

    def msg(self, text, sender=None, chat=-200, **extra):
        return {'chat': {'id': chat, 'type': 'supergroup'}, 'message_id': 99,
                'from': sender or self.human, 'text': text, **extra}

    def send(self, state, uid, text, sender=None, **kw):
        self.me = self.alpha if state == self.a else self.beta
        groups.receive(state, self.owner, uid, self.msg(text, sender, **kw), self.api)

    def open_rooms(self):
        for state, name, peer in ((self.a, 'AlphaBot', '52 @BetaBot'),
                                  (self.b, 'BetaBot', '51 @AlphaBot')):
            self.send(state, 1, '/group_on@' + name, {'id': 11})
            self.send(state, 2, '/peer@' + name + ' ' + peer, {'id': 11})
        self.sent.clear()

    def test_only_owner_opens_group_and_only_by_target(self):
        self.send(self.a, 1, '/group_on@AlphaBot')
        self.send(self.a, 2, '/group_on@BetaBot', {'id': 11})
        self.send(self.a, 3, '/group_on@AlphaBot', {'id': 11}, sender_chat={'id': -1})
        self.send(self.a, 4, '/ask@AlphaBot hello')
        self.assertFalse(self.sent)
        self.assertFalse((self.a / 'groups.json').exists())
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')

    def test_duo_then_one_relay_no_loop(self):
        self.open_rooms()
        self.send(self.a, 3, '/duo@AlphaBot 你的看法？')
        self.assertEqual(groups.tick(self.a)['decision'], 'wake')
        first = groups.claim(self.a)
        self.assertEqual(first['mode'], 'duo')
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')
        groups.finish(self.a, dict(first, text='先看证据。', chat_id=11), self.api)
        handoff = self.sent[-1]
        self.assertEqual(handoff['chat_id'], -200)
        self.assertTrue(handoff['text'].startswith('/relay@betabot '))
        self.send(self.b, 4, handoff['text'], self.alpha)
        second = groups.claim(self.b)
        self.assertIn('先看证据', second['text'])
        self.assertEqual(second['mode'], 'relay')
        groups.finish(self.b, dict(second, text='/relay@AlphaBot 继续'), self.api)
        self.send(self.a, 5, self.sent[-1]['text'], self.beta,
                  reply_to_message={'from': self.alpha})
        self.assertEqual(groups.claim(self.a), {})
        self.assertEqual(len(self.sent), 2)
        self.assertFalse(groups.finish(self.b, second, self.api)['sent'])
        self.assertFalse((self.b / 'history.jsonl').exists())

    def test_owner_sets_group_alias_and_full_name_still_works(self):
        self.open_rooms()
        self.send(self.a, 3, '/group_on@AlphaBot taffy', {'id': 11})
        self.send(self.a, 4, '/group_on@AlphaBot other', self.human)
        self.send(self.a, 5, '@taffy 今天吃啥')
        self.send(self.a, 6, '@AlphaBot 你好', {'id': 33})
        self.send(self.a, 7, '@TAFFY 明天呢', {'id': 44})
        self.send(self.a, 8, '@taffy 你好', self.beta)
        self.send(self.a, 9, '@taffy 你好', {'id': 55}, chat=-201)
        self.send(self.a, 10, '@taffy2 你好', {'id': 66}, reply_to_message={'from': self.alpha})
        self.send(self.a, 11, '@taffy', {'id': 77})
        entries = q.claim(self.a / 'groups')
        self.assertEqual([e['text'] for e in entries[:3]], ['今天吃啥', '你好', '明天呢'])
        self.assertEqual([e['update_id'] for e in entries], [5, 6, 7, 11])
        self.assertIn('打个招呼', entries[3]['text'])
        self.assertTrue(all(e['mode'] == 'ask' for e in entries))
        self.assertEqual(read(self.a / 'groups.json')['-200']['peer']['id'], 52)

    def test_native_mentions_anywhere_use_utf16_and_wake_once(self):
        self.open_rooms()
        self.send(self.a, 3, '  🌞@BetaBot，@ALPHABOT你呢？@AlphaBot', entities=[
            {'type': 'mention', 'offset': 4, 'length': 8},
            {'type': 'mention', 'offset': 13, 'length': 9},
            {'type': 'mention', 'offset': 25, 'length': 9}])
        self.assertEqual(groups.claim(self.a), {'update_id': 3, 'mode': 'ask',
                                               'text': '🌞@BetaBot，你呢？'})
        groups.finish(self.a, {'update_id': 3, 'text': '我选海边。'}, self.api)
        self.assertEqual(self.sent[0]['reply_parameters'], {'message_id': 99})
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')

    def test_selected_user_id_beats_label_and_alias(self):
        self.send(self.a, 1, '/group_on@AlphaBot taffy', {'id': 11})
        self.send(self.a, 2, '@taffy 你好', entities=[
            {'type': 'text_mention', 'offset': 0, 'length': 6, 'user': self.beta}])
        self.send(self.a, 3, '嗨，塔菲🍬在吗', entities=[
            {'type': 'text_mention', 'offset': 2, 'length': 4, 'user': self.alpha}])
        self.assertEqual(groups.claim(self.a), {'update_id': 3, 'mode': 'ask', 'text': '嗨，在吗'})

    def test_plain_chinese_with_no_spaces_and_short_alias_scope(self):
        self.send(self.a, 1, '/group_on@AlphaBot taffy', {'id': 11})
        self.send(self.a, 2, '我问问@taffy吧')
        self.send(self.a, 3, '我问问@AlphaBot吧')
        self.send(self.a, 4, '@taffy，醒了吗', {'id': 33},
                  entities=[{'type': 'mention', 'offset': 0, 'length': 6}])
        entries = q.claim(self.a / 'groups')
        self.assertEqual([e['update_id'] for e in entries], [3, 4])
        self.assertEqual(entries[0]['text'], '我问问吧')

    def test_bare_mention_without_alias_works_in_topic(self):
        self.send(self.a, 1, '/group_on@AlphaBot', {'id': 11})
        self.send(self.a, 3, '@AlphaBot', entities=[{'type': 'mention', 'offset': 0, 'length': 9}],
                  is_topic_message=True, message_thread_id=81)
        ping = groups.claim(self.a)
        self.assertIn('打个招呼', ping['text'])
        groups.finish(self.a, dict(ping, text='我在，怎么啦？'), self.api)
        self.assertEqual(self.sent[-1]['message_thread_id'], 81)
        self.assertEqual(self.sent[-1]['chat_id'], -200)

    def test_mentions_ignore_non_targets_code_email_and_bad_entities(self):
        self.open_rooms()
        self.send(self.a, 3, '@AlphaBot', entities=[{'type': 'code', 'offset': 0, 'length': 9}])
        self.send(self.a, 4, '问问 @AlphaBot2，hello@AlphaBot.com')
        self.send(self.a, 5, '🌞@AlphaBot', entities=[{'type': 'mention', 'offset': 1, 'length': 9}])
        self.send(self.a, 6, '@AlphaBot', entities=[{'type': 'mention', 'offset': 0, 'length': 10}])
        self.send(self.a, 7, '@AlphaBot', entities=[{'type': 'text_mention', 'offset': 0, 'length': 9}])
        self.send(self.a, 8, '你好 @BetaBot', entities=[{'type': 'mention', 'offset': 3, 'length': 8}])
        self.send(self.a, 9, '@AlphaBot', self.alpha, entities=[{'type': 'mention', 'offset': 0, 'length': 9}])
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')

    def test_media_caption_only_passes_mentioned_text(self):
        self.open_rooms()
        self.send(self.a, 3, None, {'id': 11}, caption='/group_off@AlphaBot')
        self.send(self.a, 4, None, caption='无关图片', photo=[{'file_id': 'ignored'}])
        self.send(self.a, 5, None, caption='配个标题 @AlphaBot', photo=[{'file_id': 'ignored'}],
                  caption_entities=[{'type': 'mention', 'offset': 5, 'length': 9}])
        self.assertEqual(groups.claim(self.a), {'update_id': 5, 'mode': 'ask', 'text': '配个标题'})

    def test_peer_native_mention_is_terminal_and_requires_identity(self):
        self.open_rooms()
        entities = [{'type': 'mention', 'offset': 0, 'length': 9}]
        self.send(self.a, 3, '@AlphaBot 在吗', dict(self.beta, id=99), entities=entities)
        self.send(self.a, 4, '@AlphaBot 在吗', dict(self.beta, username='FakeBot'), entities=entities)
        self.send(self.a, 5, '@AlphaBot 在吗', self.beta, entities=entities,
                  reply_to_message={'from': self.alpha})
        self.send(self.a, 6, '@AlphaBot 在吗', self.beta, entities=entities)
        ping = groups.claim(self.a)
        self.assertEqual(ping, {'update_id': 6, 'text': '在吗', 'mode': 'relay'})
        groups.finish(self.a, dict(ping, text='在啊，@BetaBot'), self.api)
        self.assertNotIn('@BetaBot', self.sent[0]['text'])
        self.send(self.b, 7, self.sent[0]['text'], self.alpha, reply_to_message={'from': self.beta})
        self.assertEqual(groups.tick(self.b)['decision'], 'silent')

    def test_invalid_alias_does_not_open_room_and_can_clear_alias(self):
        self.send(self.a, 1, '/group_on@AlphaBot a b', {'id': 11})
        self.assertFalse(read(self.a / 'groups.json'))
        self.send(self.a, 2, '/group_on@AlphaBot @Taffy', {'id': 11})
        self.assertEqual(read(self.a / 'groups.json')['-200']['alias'], 'taffy')
        self.send(self.a, 3, '/group_on@AlphaBot AlphaBot', {'id': 11})
        self.send(self.a, 4, '@taffy 你好')
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')

    def test_group_topic_and_rate_limit(self):
        self.open_rooms()
        self.send(self.a, 7, '/ask@AlphaBot 问题', is_topic_message=True, message_thread_id=82)
        self.send(self.a, 7, '/ask@AlphaBot 问题')
        self.send(self.a, 8, '/ask@AlphaBot 又一个问题')
        self.send(self.a, 9, '@AlphaBot 你好', {'id': 33})
        first = groups.claim(self.a)
        self.assertEqual(first, {'update_id': 7, 'mode': 'ask', 'text': '问题'})
        groups.finish(self.a, dict(first, text='好'), self.api)
        self.assertEqual(self.sent[0]['message_thread_id'], 82)
        self.assertEqual(self.sent[0]['reply_parameters'], {'message_id': 99})
        self.assertEqual(groups.claim(self.a)['update_id'], 9)

    def test_ignore_non_target_non_peer_forgery_and_unknown_chat(self):
        self.open_rooms()
        self.send(self.a, 3, '/relay@AlphaBot hello')
        self.send(self.a, 4, '/relay@AlphaBot hello', dict(self.beta, id=99))
        self.send(self.a, 5, '/relay@AlphaBot hello', dict(self.beta, username='wrong'))
        self.send(self.a, 6, '/duo@AlphaBot hello', self.beta)
        self.send(self.a, 7, '/ask@AlphaBot hello', chat=-123)
        self.send(self.a, 8, '/status')
        self.send(self.a, 9, '/ask@BetaBot hello', reply_to_message={'from': self.alpha})
        self.send(self.a, 10, '群里闲聊')
        self.assertEqual(groups.tick(self.a)['decision'], 'silent')

    def test_disable_revokes_inflight_reply(self):
        self.open_rooms()
        self.send(self.a, 7, '为什么', reply_to_message={'from': self.alpha, 'text': '前言'})
        item = groups.claim(self.a)
        self.assertIn('前言', item['text'])
        self.send(self.a, 8, '/group_off@AlphaBot', {'id': 11})
        self.send(self.a, 9, '/group_on@AlphaBot', {'id': 11})
        self.assertFalse(groups.finish(self.a, item, self.api)['sent'])

    def test_mixed_poll_isolates_dm_and_group_and_idle_is_alive(self):
        self.open_rooms()
        write(self.a / 'pairing.json', {'bound': self.owner})
        dm = {'chat': {'id': 11, 'type': 'private'}, 'from': {'id': 11}, 'text': 'secret'}
        batch = [{'update_id': 3, 'message': self.msg('public @AlphaBot', entities=[
                     {'type': 'mention', 'offset': 7, 'length': 9}])},
                 {'update_id': 4, 'message': dm}]
        fake = Mock(side_effect=[{'ok': True, 'result': batch}, {'ok': True},
                                 {'ok': False, 'error_code': 409}, TimeoutError(),
                                 {'ok': True, 'result': []}])
        paths = {key: str(self.a / Path(getattr(poll, key)).name)
                 for key in vars(poll) if key.endswith('_FILE')}
        with patch.multiple(poll, STATE=str(self.a), call=fake, **paths), \
                contextlib.redirect_stdout(io.StringIO()):
            poll.main()
            self.assertEqual([e['text'] for e in q.claim(self.a)], ['secret'])
            self.assertEqual(groups.claim(self.a)['text'], 'public')
            poll.main()
            self.assertEqual(read(self.a / 'heartbeat.json')['error'], 'conflict')
            poll.main()
            self.assertEqual(read(self.a / 'heartbeat.json')['error'], 'network')
            poll.main()
            self.assertEqual(read(self.a / 'heartbeat.json')['failures'], 0)
            self.assertEqual((self.a / 'offset').read_text(), '5')


class Deployment(unittest.TestCase):
    @unittest.skipUnless(shutil.which('bash'), 'Bash required for Muse runtime')
    def test_bash_dispatch_dedup_recovery_and_delivery_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            connector = home / 'workspace/custom-connectors/custom.telegram/bin'
            shutil.copytree(ROOT / 'bin', connector, ignore=shutil.ignore_patterns('__pycache__'))
            state = home / 'hooks/state/telegram-inbox'
            write(state / 'settings.json', {'voice': False})
            write(state / 'pairing.json', {'bound': {'from_id': 11, 'chat_id': 11}})
            write(home / 'hooks/definitions/telegram-inbox.json',
                  {'script_path': str(ROOT / 'hooks/telegram-inbox.sh'), 'enabled': True})
            notes = home / 'workspace/museai2bot/shared-notes.md'
            notes.parent.mkdir(parents=True)
            notes.touch()
            wd.heartbeat(state)
            runtime = home / 'runtime.sh'
            runtime.write_text('''
python3() { "$RUN_PYTHON" "$@"; }
silent() { echo silent; exit 0; }
wake() { echo wake; exit "${WAKE_RC:-0}"; }
log() { :; }
''', encoding='utf-8', newline='\n')
            def hook(name='watchdog', dry=False, failure=False):
                env = dict(os.environ, HOME=home.as_posix(), USERPROFILE=str(home),
                           RUN_PYTHON=Path(sys.executable).as_posix(),
                           HATCH_HOOK_RUNTIME=runtime.as_posix(),
                           HATCH_HOOK_DRY_RUN=str(int(dry)), WAKE_RC=str(int(failure)))
                result = subprocess.run(['bash', str(ROOT / 'hooks' / f'telegram-{name}.sh')],
                                        env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, int(failure), result.stderr)
                return result.stdout.strip()
            self.assertEqual(hook('inbox', dry=True), 'silent')
            self.assertEqual(hook('groups'), 'silent')
            self.assertEqual(hook(), 'silent')
            wd.heartbeat(state, 'auth')
            self.assertEqual(hook(dry=True), 'silent')
            self.assertEqual(hook(), 'wake')
            self.assertEqual(hook(), 'silent')
            wd.heartbeat(state)
            self.assertEqual(hook(), 'silent')
            wd.heartbeat(state, 'auth')
            self.assertEqual(hook(failure=True), 'wake')
            record = read(home / 'hooks/state/telegram-watchdog/incidents.json')['auth']
            self.assertFalse(record.get('dispatched'))
            self.assertGreater(record['retry_at'], time.time())
            (connector / 'watchdog.py').unlink()
            self.assertEqual(hook(), 'wake')
            self.assertEqual(hook(), 'silent')

    def test_hook_manifest(self):
        for name, delay in [('inbox', 30), ('watchdog', 300), ('groups', 30)]:
            file = ROOT / 'hooks' / f'telegram-{name}.json'
            data = read(file)
            self.assertEqual(data['id'], file.stem)
            self.assertEqual(data['poll_interval_secs'], delay)
            self.assertEqual(Path(data['script_path']).name, file.with_suffix('.sh').name)
            self.assertEqual(data['delivery']['surface'], 'main')

    @unittest.skipUnless(shutil.which('bash'), 'Bash required for deployment')
    def test_deploy_twice_keep_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            env = dict(os.environ, HOME=temp, USERPROFILE=temp)
            def run():
                out = subprocess.run([sys.executable, str(ROOT / 'deploy.py'), '--bot', 'AlphaBot'],
                                     env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(out.returncode, 0, out.stderr)
                return json.loads(out.stdout)
            self.assertGreater(run()['changed'], 0)
            path = home / 'hooks/state/telegram-inbox/pairing.json'
            write(path, {'bound': {'from_id': 99, 'chat_id': 99}})
            self.assertEqual(run()['changed'], 0)
            self.assertEqual(read(path)['bound']['from_id'], 99)
            config = read(home / 'workspace/museai2bot/definitions/telegram-inbox.json')
            self.assertIn('@AlphaBot', config['prompt'])
            self.assertTrue(Path(config['script_path']).is_file())


if __name__ == '__main__':
    unittest.main(verbosity=2)
