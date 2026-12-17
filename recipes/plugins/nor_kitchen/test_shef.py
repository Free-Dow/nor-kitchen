import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, connections
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from cookbook.models import Recipe, Space, UserSpace

from .models import RecipeDraft
from .paperclip import Paperclip, PaperclipError
from .tests import save_draft_fixture


class MockPaperclip:
    def __init__(self, config):
        self.config = config
        self.issues = {}
        self.comments = {}
        self.posts = []
        self.fail_create = False
        self.fail_post = False
        self.fail_poll = False
        self.visibility = 'private'

    def request(self, method, path, payload=None):
        if path == f'/api/companies/{self.config.company_id}/issues' and method == 'POST':
            issue = self.issues.setdefault(payload['idempotencyKey'], {
                'id': str(uuid4()), 'companyId': self.config.company_id,
                'visibility': self.visibility, 'assigneeAgentId': payload['assigneeAgentId'],
            })
            self.comments.setdefault(issue['id'], [])
            if self.fail_create:
                self.fail_create = False
                raise PaperclipError
            return issue
        prefix, issue_id, tail = path.rsplit('/', 2)
        assert prefix == '/api/issues' and tail == 'comments' and issue_id in self.comments
        if method == 'GET':
            if self.fail_poll:
                raise PaperclipError
            return self.comments[issue_id].copy()
        self.posts.append(payload['body'])
        comment = self.add(issue_id, self.config.relay_agent_id, payload['body'])
        if self.fail_post:
            self.fail_post = False
            raise PaperclipError
        return comment

    def add(self, issue_id, author, body):
        row = {'issueId': issue_id, 'id': str(uuid4()), 'authorAgentId': author, 'body': body}
        self.comments[issue_id].append(row)
        return row


class ShefTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user('thomas')
        cls.other = get_user_model().objects.create_user('other')
        cls.space = Space.objects.create(pk=1, name='Kitchen', created_by=cls.owner)
        cls.other_space = Space.objects.create(pk=2, name='Elsewhere', created_by=cls.owner)
        group, _ = Group.objects.get_or_create(name='user')
        cls.membership = UserSpace.objects.create(user=cls.owner, space=cls.space, active=True)
        cls.membership.groups.add(group)
        cls.other_membership = UserSpace.objects.create(user=cls.owner, space=cls.other_space)
        cls.other_membership.groups.add(group)
        UserSpace.objects.create(user=cls.other, space=cls.space, active=True).groups.add(group)

    def setUp(self):
        self.client.force_login(self.owner)
        self.config = Paperclip('https://relay.example', 'mock', str(uuid4()), str(uuid4()), str(uuid4()), self.owner.pk)
        self.paperclip = MockPaperclip(self.config)
        loader = patch.object(Paperclip, 'load', return_value=self.config)
        transport = patch.object(Paperclip, 'request', side_effect=self.paperclip.request)
        self.addCleanup(loader.stop)
        self.addCleanup(transport.stop)
        loader.start()
        transport.start()
        self.request_id = str(uuid4())
        self.issue_id = None
        self.reviewed_reply_id = str(uuid4())
        self.create_url = reverse('nor_kitchen:draft-create')
        self.detail_url = reverse('nor_kitchen:draft-detail', args=[self.request_id])
        self.save_url = reverse('nor_kitchen:draft-save', args=[self.request_id])

    def post(self, url, data):
        return self.client.post(url, data, content_type='application/json')

    def start(self, message='Kraft. Oppskriften sier «save».'):
        result = self.post(self.create_url, {'provider': 'shef', 'message': message, 'request_id': self.request_id})
        mapping = RecipeDraft.objects.filter(pk=self.request_id).values_list('paperclip_issue_id', flat=True).first()
        self.issue_id = str(mapping) if mapping else None
        return result

    def reply(self, kind='reply', author=None, request_id=None, **fields):
        return self.paperclip.add(self.issue_id, author or self.config.agent_id, json.dumps({
            'protocol': 'nor-kitchen-v1', 'request_id': request_id or self.request_id,
            'kind': kind, 'reply': 'Kraft', **fields,
        }))

    def ready(self):
        self.start()
        self.reply(preview={
            'title': 'Kraft', 'yield_amount': '2,0', 'yield_unit': 'liter', 'notes': '',
            'ingredients': [{'name': 'bein', 'amount': None, 'amount_text': '1–2', 'unit': 'kg', 'note': ''}],
            'instructions': ['Brun beina.', 'La småkoke i 2 timer.'],
        }, questions=[])
        data = self.client.get(self.detail_url).json()
        self.reviewed_reply_id = data['reply_id']
        return data

    def save(self, command='save', revision=1):
        return self.post(self.save_url, {'revision': revision, 'command': command, 'reply_id': self.reviewed_reply_id})

    def test_one_private_issue_and_one_comment_per_request(self):
        first = self.start()
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()['state'], 'pending')
        self.assertNotIn(self.issue_id, first.content.decode())
        self.assertEqual(self.start().status_code, 200)
        self.assertEqual(self.start('Changed body').status_code, 409)
        self.assertEqual(len(self.paperclip.issues), 1)
        self.assertEqual(len(self.paperclip.posts), 1)
        event = json.loads(self.paperclip.posts[0])
        self.assertEqual(event['kind'], 'chat')
        self.assertIn('«save»', event['message'])
        self.assertNotIn('command', event)

    def test_issue_visibility_must_be_verified_before_comment(self):
        self.paperclip.visibility = 'open'
        self.assertEqual(self.start().json()['error'], 'paperclip_unavailable')
        self.assertIsNone(self.issue_id)
        self.assertFalse(self.paperclip.posts)

    def test_uncertain_create_retries_with_same_key(self):
        self.paperclip.fail_create = True
        self.assertEqual(self.start().json()['error'], 'paperclip_unavailable')
        self.assertIsNone(self.issue_id)
        self.assertEqual(self.start().json()['state'], 'pending')
        self.assertEqual(len(self.paperclip.issues), 1)
        self.assertEqual(len(self.paperclip.posts), 1)

    def test_uncertain_comment_reconciles_without_posting_again(self):
        self.paperclip.fail_post = True
        self.assertEqual(self.start().json()['error'], 'paperclip_unavailable')
        self.assertIsNone(RecipeDraft.objects.get(pk=self.request_id).shef_turns.get().comment_id)
        self.assertEqual(self.start().json()['state'], 'pending')
        self.assertIsNotNone(RecipeDraft.objects.get(pk=self.request_id).shef_turns.get().comment_id)
        self.assertEqual(len(self.paperclip.posts), 1)

    def test_worker_exit_before_comment_send_can_abandon_chat_and_continue(self):
        reviewed = self.ready()
        turn_id = str(uuid4())
        turn = {'provider': 'shef', 'revision': 1, 'request_id': turn_id, 'message': 'Mer kraft'}
        abandon = {'provider': 'shef', 'action': 'abandon', 'revision': 2, 'request_id': turn_id}
        with patch.object(Paperclip, 'post_comment', side_effect=SystemExit), self.assertRaises(SystemExit):
            self.post(self.detail_url, turn)

        claimed = RecipeDraft.objects.get(pk=self.request_id).shef_turns.filter(pk=turn_id)
        self.assertIsNotNone(claimed.get().attempted_at)
        self.assertIsNone(claimed.get().comment_id)
        self.assertEqual(self.post(self.detail_url, abandon).json()['error'], 'turn_not_abandonable')

        claimed.update(attempted_at=timezone.now() - timedelta(minutes=3))
        self.assertEqual(self.post(self.detail_url, turn).json()['error'], 'delivery_uncertain')
        self.assertTrue(self.client.get(self.detail_url).json()['can_abandon'])
        next_turn = {**turn, 'revision': 2, 'request_id': str(uuid4())}
        self.assertEqual(self.post(self.detail_url, next_turn).json()['error'], 'turn_pending')
        self.assertEqual(len(self.paperclip.posts), 1)

        abandoned = self.post(self.detail_url, abandon).json()
        self.assertEqual(abandoned['error'], 'chat_abandoned')
        self.assertFalse(abandoned['can_abandon'])
        self.assertEqual(abandoned['preview'], reviewed['preview'])
        self.assertEqual(abandoned['questions'], reviewed['questions'])
        self.assertEqual(self.post(self.detail_url, abandon).json(), abandoned)
        self.assertEqual(self.save(revision=2).json()['error'], 'invalid_draft')

        # A late comment and authenticated reply cannot replace the reviewed preview.
        self.paperclip.add(self.issue_id, self.config.relay_agent_id, json.dumps({
            'protocol': 'nor-kitchen-v1', 'kind': 'chat', 'request_id': turn_id, 'message': turn['message'],
        }, ensure_ascii=False, sort_keys=True))
        self.reply(request_id=turn_id, preview={**reviewed['preview'], 'title': 'Late'}, questions=[])
        self.assertEqual(self.client.get(self.detail_url).json(), abandoned)

        continued = self.post(self.detail_url, next_turn).json()
        self.assertEqual(continued['revision'], 3)
        self.assertEqual(continued['state'], 'pending')
        self.assertEqual(continued['preview'], reviewed['preview'])
        self.assertEqual(self.post(self.detail_url, abandon).json()['error'], 'draft_changed')
        self.assertEqual(len(self.paperclip.posts), 2)

    def test_worker_exit_before_save_send_keeps_save_locked(self):
        self.ready()
        with patch.object(Paperclip, 'post_comment', side_effect=SystemExit), self.assertRaises(SystemExit):
            self.save()
        saves = RecipeDraft.objects.get(pk=self.request_id).shef_turns.filter(kind='save')
        saves.update(attempted_at=timezone.now() - timedelta(minutes=3))
        pending = self.save().json()
        self.assertEqual(pending['error'], 'delivery_uncertain')
        self.assertFalse(pending['can_abandon'])
        self.assertEqual(self.post(self.detail_url, {
            'provider': 'shef', 'action': 'abandon', 'revision': 1, 'request_id': pending['request_id'],
        }).json()['error'], 'turn_not_abandonable')
        self.assertEqual(self.post(self.detail_url, {
            'provider': 'shef', 'revision': 1, 'request_id': str(uuid4()), 'message': 'Mer kraft',
        }).json()['error'], 'draft_closed')
        self.assertEqual(len(self.paperclip.posts), 1)

    def test_forged_unrelated_and_duplicate_replies(self):
        self.start()
        self.reply('error', author=str(uuid4()))
        self.reply('error', request_id=str(uuid4()))
        wrong_issue = self.reply('error')
        wrong_issue['issueId'] = str(uuid4())
        self.assertEqual(self.client.get(self.detail_url).json()['state'], 'pending')
        real = self.reply('error')
        data = self.client.get(self.detail_url).json()
        self.assertEqual(data['reply_id'], real['id'])
        self.assertEqual(data['error'], 'reply_failed')
        self.reply('error')
        self.assertEqual(self.client.get(self.detail_url).json(), data)

    def test_preview_preserves_ranges_order_and_decimal_comma(self):
        data = self.ready()
        self.assertEqual(data['state'], 'reply')
        self.assertEqual(data['preview']['ingredients'][0]['amount_text'], '1–2')
        self.assertEqual(data['preview']['instructions'], ['Brun beina.', 'La småkoke i 2 timer.'])
        self.assertEqual(data['preview']['yield_amount'], '2.000000')
        second = {'provider': 'shef', 'message': 'Takk', 'revision': 1, 'request_id': str(uuid4())}
        self.assertEqual(self.post(self.detail_url, second).json()['revision'], 2)
        self.assertEqual(self.post(self.detail_url, second).json()['revision'], 2)
        self.assertEqual(self.post(self.detail_url, {**second, 'revision': 2, 'request_id': str(uuid4())}).json()['error'],
                         'turn_pending')
        self.assertEqual(len(self.paperclip.posts), 2)

    def test_poll_failure_can_recover(self):
        self.start()
        self.paperclip.fail_poll = True
        self.assertEqual(self.client.get(self.detail_url).json()['error'], 'paperclip_unavailable')
        self.paperclip.fail_poll = False
        self.assertEqual(self.client.get(self.detail_url).json()['state'], 'pending')

    def test_save_only_accepts_explicit_current_action_and_verified_receipt(self):
        self.ready()
        self.assertEqual(self.post(self.save_url, {'revision': 1, 'reply_id': self.reviewed_reply_id}).status_code, 400)
        self.assertEqual(self.save(revision=2).status_code, 409)
        self.assertEqual(self.post(self.save_url, {'revision': 1, 'command': 'save', 'reply_id': str(uuid4())}).status_code, 409)
        self.assertEqual(len(self.paperclip.posts), 1)
        self.paperclip.fail_post = True
        self.assertEqual(self.save().json()['error'], 'paperclip_unavailable')
        pending = self.save().json()
        self.assertEqual(pending['state'], 'pending')
        self.assertEqual(len(self.paperclip.posts), 2)
        self.assertEqual(self.save('archive').status_code, 409)
        event = json.loads(self.paperclip.posts[-1])
        self.assertEqual(event['kind'], 'save')
        self.assertEqual(event['command'], 'save')

        recipe = Recipe.objects.create(name='Kraft', space=self.space, created_by=self.owner)
        self.reply('receipt', author=self.config.relay_agent_id, request_id=pending['request_id'], recipe_id=recipe.pk)
        self.assertEqual(self.client.get(self.detail_url).json()['state'], 'pending')
        self.reply('receipt', request_id=pending['request_id'], recipe_id=recipe.pk, url='https://elsewhere.example')
        data = self.save().json()
        self.assertEqual(data['state'], 'saved')
        self.assertEqual(data['saved_recipe_id'], recipe.pk)
        self.assertEqual(data['recipe_url'], reverse('index') + f'recipe/{recipe.pk}')
        self.assertEqual(len(self.paperclip.posts), 2)

    def test_foreign_space_receipt_and_save_failure_are_terminal(self):
        for kind, expected in [('receipt', 'invalid_receipt'), ('error', 'save_uncertain')]:
            with self.subTest(kind=kind):
                preview = self.ready()['preview']
                pending = self.save('archive').json()
                recipe = Recipe.objects.create(name='Elsewhere', space=self.other_space, created_by=self.owner)
                self.reply(kind, request_id=pending['request_id'], recipe_id=recipe.pk)
                data = self.client.get(self.detail_url).json()
                self.assertIsNone(data['recipe_url'])
                self.assertEqual(data['error'], expected)
                post_count = len(self.paperclip.posts)
                self.assertEqual(self.save('archive').json(), data)
                self.assertEqual(len(self.paperclip.posts), post_count)
                followup = self.post(self.detail_url, {
                    'provider': 'shef', 'message': 'Endre tittelen', 'revision': 1, 'request_id': str(uuid4()),
                }).json()
                self.assertEqual(followup['revision'], 2)
                self.reply(request_id=followup['request_id'], preview=preview, questions=[])
                self.reviewed_reply_id = self.client.get(self.detail_url).json()['reply_id']
                self.assertEqual(self.save(revision=2).json(), {'error': 'save_unresolved'})
                self.assertEqual(len(self.paperclip.posts), post_count + 1)
                self.request_id = str(uuid4())
                self.detail_url = reverse('nor_kitchen:draft-detail', args=[self.request_id])
                self.save_url = reverse('nor_kitchen:draft-save', args=[self.request_id])

    def test_confirmed_no_write_allows_a_new_explicit_save_after_correction(self):
        preview = self.ready()['preview']
        pending = self.save().json()
        self.reply('error', request_id=pending['request_id'], outcome='no_write')
        self.assertEqual(self.save().json()['error'], 'save_failed')
        self.assertEqual(len(self.paperclip.posts), 2)

        followup = self.post(self.detail_url, {
            'provider': 'shef', 'message': 'Endre tittelen', 'revision': 1, 'request_id': str(uuid4()),
        }).json()
        self.reply(request_id=followup['request_id'], preview={**preview, 'title': 'Ny kraft'}, questions=[])
        self.reviewed_reply_id = self.client.get(self.detail_url).json()['reply_id']
        retry = self.save(revision=2).json()
        self.assertEqual(retry['state'], 'pending')
        self.assertNotEqual(retry['request_id'], pending['request_id'])
        self.assertEqual(len(self.paperclip.posts), 4)

    def test_requires_thomas_active_space_membership_owner_and_csrf(self):
        self.start()
        self.assertEqual(self.client.get(reverse('nor_kitchen:providers')).json(), {'shef': True})
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('nor_kitchen:providers')).json(), {'shef': False})
        self.assertEqual(self.start().status_code, 403)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.save().status_code, 404)

        self.client.force_login(self.owner)
        UserSpace.objects.filter(pk=self.membership.pk).update(active=False)
        UserSpace.objects.filter(pk=self.other_membership.pk).update(active=True)
        self.assertEqual(self.start().status_code, 403)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)

        UserSpace.objects.filter(pk=self.other_membership.pk).update(active=False)
        UserSpace.objects.filter(pk=self.membership.pk).update(active=True)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.save_url, {'revision': 1, 'command': 'save'}, content_type='application/json').status_code, 403)
        self.membership.groups.clear()
        self.assertEqual(self.client.get(self.detail_url).status_code, 403)


class ConcurrentShefSaveTests(TransactionTestCase):
    def test_overlapping_save_requests_post_one_command(self):
        if not connection.features.has_select_for_update:
            self.skipTest('Requires row-level locking.')
        owner = get_user_model().objects.create_user('thomas')
        space = Space.objects.create(pk=1, name='Kitchen', created_by=owner)
        group, _ = Group.objects.get_or_create(name='user')
        UserSpace.objects.create(user=owner, space=space, active=True).groups.add(group)
        config = Paperclip('https://relay.example', 'mock', str(uuid4()), str(uuid4()), str(uuid4()), owner.pk)
        paperclip = MockPaperclip(config)
        draft = save_draft_fixture(owner, space)
        draft.provider = 'shef'
        draft.shef_agent_id = config.agent_id
        draft.paperclip_issue_id = uuid4()
        draft.save()
        reply_id = uuid4()
        draft.shef_turns.create(kind='chat', revision=1, payload={}, reply_id=reply_id)
        paperclip.comments[str(draft.paperclip_issue_id)] = []
        url = reverse('nor_kitchen:draft-save', args=[draft.pk])
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(owner)

        started = Event()
        release = Event()

        def transport(method, path, payload=None):
            if method == 'POST':
                started.set()
                if not release.wait(10):
                    raise AssertionError('Save request failed to overlap.')
            return paperclip.request(method, path, payload)

        def save(client):
            try:
                result = client.post(
                    url, {'revision': 1, 'command': 'save', 'reply_id': str(reply_id)}, content_type='application/json',
                )
                return result.status_code, result.json()
            finally:
                connections.close_all()

        with (patch.object(Paperclip, 'load', return_value=config),
              patch.object(Paperclip, 'request', side_effect=transport),
              ThreadPoolExecutor(max_workers=2) as pool):
            first = pool.submit(save, clients[0])
            try:
                self.assertTrue(started.wait(10))
                second = pool.submit(save, clients[1]).result(timeout=10)
            finally:
                release.set()
            original = first.result(timeout=10)
        self.assertEqual(second, original)
        self.assertEqual(original[1]['state'], 'pending')
        self.assertEqual(len(paperclip.posts), 1)


class PaperclipTransportTests(SimpleTestCase):
    def test_state_file_enforces_mode(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'shef.json'
            data = {
                'url': 'https://relay.example', 'token': 'test-secret', 'thomas_user_id': 2,
                **{key: str(uuid4()) for key in ('company_id', 'agent_id', 'relay_agent_id')},
            }
            path.write_text(json.dumps(data))
            with patch.dict('os.environ', {'NOR_SHEF_STATE_FILE': str(path)}):
                path.chmod(0o644)
                with self.assertRaises(PaperclipError):
                    Paperclip.load()
                path.chmod(0o600)
                self.assertNotIn(data['token'], repr(Paperclip.load()))

    def test_network_error_is_sanitized_and_redirects_are_disabled(self):
        config = Paperclip('https://relay.example', 'mock', str(uuid4()), str(uuid4()), str(uuid4()), 2)
        with patch('requests.Session.request', side_effect=requests.Timeout('private recipe')) as request:
            with self.assertRaises(PaperclipError) as error:
                config.request('GET', '/api/issues/example/comments')
        self.assertEqual(str(error.exception), '')
        self.assertFalse(request.call_args.kwargs['allow_redirects'])
