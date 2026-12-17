import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse
from litellm import ModelResponse

from cookbook.models import AiLog, AiProvider, Recipe, Space, UserSpace

from .models import RecipeDraft


class RecipeDraftTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user('cook')
        cls.other_user = user_model.objects.create_user('other-cook')
        cls.space = Space.objects.create(name='Kitchen', created_by=cls.owner)
        cls.other_space = Space.objects.create(name='Other kitchen', created_by=cls.owner)
        group, _ = Group.objects.get_or_create(name='user')
        cls.membership = UserSpace.objects.create(user=cls.owner, space=cls.space, active=True)
        cls.other_membership = UserSpace.objects.create(user=cls.owner, space=cls.other_space)
        cls.membership.groups.add(group)
        cls.other_membership.groups.add(group)
        UserSpace.objects.create(user=cls.other_user, space=cls.space, active=True).groups.add(group)
        cls.provider = AiProvider.objects.create(
            name='Test model', space=cls.space, api_key='test-secret', model_name='openai/gpt-4o',
        )

    def setUp(self):
        self.client.force_login(self.owner)
        self.drafts_url = reverse('nor_kitchen:draft-create')
        patcher = patch('recipes.plugins.nor_kitchen.provider.completion')
        self.addCleanup(patcher.stop)
        self.completion = patcher.start()

    def set_provider_result(self, yield_amount=None, questions=None):
        result = {
            'preview': {
                'title': 'Kraft',
                'yield_amount': yield_amount,
                'yield_unit': 'liter',
                'ingredients': [
                    {'name': 'bein', 'amount': None, 'unit': 'kg', 'amount_text': '1–2', 'note': ''},
                    {'name': 'salt', 'amount': None, 'unit': '', 'amount_text': 'etter smak', 'note': 'Smak til på slutten.'},
                    {'name': 'løk', 'amount': None, 'unit': '', 'amount_text': '', 'note': ''},
                ],
                'instructions': ['Brun beina.', 'La småkoke i 2 timer.'],
                'notes': 'Start med 4 liter vann.',
            },
            'questions': ['How much løk do you use?', 'How much does the finished recipe make, and in what unit?'],
        }
        if yield_amount is not None:
            result['questions'] = ['How much løk do you use?']
        if questions is not None:
            result['questions'] = questions
        self.completion.return_value = ModelResponse(
            model='gpt-4o',
            choices=[{'index': 0, 'message': {'role': 'assistant', 'content': json.dumps(result)}}],
            usage={'prompt_tokens': 10, 'completion_tokens': 20, 'total_tokens': 30},
        )

    def turn(self, url, message, **extra):
        return self.client.post(
            url, {'message': message, 'provider_id': self.provider.pk, **extra}, content_type='application/json',
        )

    def start_draft(self):
        self.set_provider_result()
        response = self.turn(self.drafts_url, 'Kraft med 1–2 kg bein, løk og salt etter smak. Start med 4 liter vann.')
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        return data, reverse('nor_kitchen:draft-detail', args=[data['id']])

    def test_follow_up_revises_one_draft_and_preserves_details(self):
        initial, url = self.start_draft()
        self.assertIsNone(initial['preview']['yield_amount'])
        self.assertEqual(len(initial['questions']), 2)

        self.set_provider_result('2,5')
        response = self.turn(url, 'Det ble 2,5 liter ferdig kraft.', revision=1)
        self.assertEqual(response.status_code, 200, response.content)
        revised = response.json()
        self.assertEqual(revised['id'], initial['id'])
        self.assertEqual(revised['revision'], 2)
        self.assertEqual(revised['preview']['yield_amount'], '2.500000')
        self.assertEqual(revised['preview']['ingredients'], initial['preview']['ingredients'])
        self.assertEqual(revised['preview']['instructions'], ['Brun beina.', 'La småkoke i 2 timer.'])
        self.assertEqual(revised['preview']['notes'], 'Start med 4 liter vann.')
        self.assertEqual(revised['questions'], ['How much løk do you use?'])
        call = self.completion.call_args.kwargs
        self.assertEqual(call['api_key'], 'test-secret')
        self.assertEqual(json.loads(call['messages'][1]['content'])['previous']['preview'], initial['preview'])
        self.assertNotContains(response, 'test-secret')
        self.assertEqual(self.client.get(url).json(), revised)
        self.assertEqual(RecipeDraft.objects.count(), 1)
        self.assertFalse(Recipe._base_manager.exists())
        self.assertEqual(AiLog.objects.filter(function="NOR_RECIPE_DRAFT", space=self.space).count(), 2)

    def test_partial_provider_questions_cover_each_missing_amount(self):
        yield_question = 'How much does the finished recipe make, and in what unit?'
        onion_question = 'How much løk do you use?'
        for supplied, missing in [(onion_question, yield_question), (yield_question, onion_question)]:
            with self.subTest(supplied=supplied):
                self.set_provider_result(questions=[supplied])
                response = self.turn(self.drafts_url, 'Kraft med bein, løk og salt etter smak.')
                self.assertEqual(response.status_code, 201, response.content)
                draft = response.json()
                self.assertEqual(draft['questions'], [supplied, missing])
                self.assertEqual(
                    [ingredient['amount_text'] for ingredient in draft['preview']['ingredients']], ['1–2', 'etter smak', ''],
                )

    def test_draft_is_private_to_owner_and_active_space(self):
        _, url = self.start_draft()
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.turn(url, 'Change the draft', revision=1).status_code, 404)

        self.client.force_login(self.owner)
        UserSpace.objects.filter(pk=self.membership.pk).update(active=False)
        UserSpace.objects.filter(pk=self.other_membership.pk).update(active=True)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.turn(url, 'Change the draft', revision=1).status_code, 404)
        self.assertEqual(self.turn(self.drafts_url, 'Use the other space provider').status_code, 503)
        self.assertEqual(self.completion.call_count, 1)

    def test_anonymous_and_csrf_protected_writes(self):
        self.client.logout()
        self.assertEqual(self.turn(self.drafts_url, 'Start a draft').status_code, 302)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.owner)
        self.assertEqual(self.turn(self.drafts_url, 'Start a draft').status_code, 403)
        self.completion.assert_not_called()
        token_response = self.client.get(reverse('nor_kitchen:index'))
        token = token_response.cookies['csrftoken'].value
        self.set_provider_result()
        response = self.client.post(
            self.drafts_url, {'message': 'Start a draft', 'provider_id': self.provider.pk},
            content_type='application/json', HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_provider_failure_and_stale_revision_leave_draft_available(self):
        initial, url = self.start_draft()
        self.completion.side_effect = RuntimeError('internal provider data')
        failure = self.turn(url, 'Revise the draft', revision=1)
        self.assertEqual(failure.status_code, 502)
        self.assertNotContains(failure, 'internal provider data', status_code=502)
        self.assertEqual(self.turn(url, 'Revise the draft', revision=2).status_code, 409)
        self.assertEqual(self.client.get(url).json(), initial)
        self.assertEqual(self.completion.call_count, 2)

    def test_concurrent_turn_cannot_overwrite_newer_revision(self):
        _, url = self.start_draft()
        result = self.completion.return_value

        def concurrent_turn(**kwargs):
            RecipeDraft.objects.update(revision=2)
            return result

        self.completion.side_effect = concurrent_turn
        self.assertEqual(self.turn(url, 'Revise the draft', revision=1).status_code, 409)
        self.assertEqual(self.client.get(url).json()['revision'], 2)
