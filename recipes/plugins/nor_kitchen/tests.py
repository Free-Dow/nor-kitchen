import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django_scopes import scope
from litellm import ModelResponse
from rest_framework.exceptions import ValidationError

from cookbook.models import AiLog, AiProvider, Food, Ingredient, Recipe, Space, Step, Unit, UserSpace

from .models import RecipeDraft
from .save import create_native_recipe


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

    def test_direct_provider_is_pinned(self):
        _, url = self.start_draft()
        other_provider = AiProvider.objects.create(name='Another model', space=self.space, model_name='openai/gpt-4o')
        response = self.client.post(url, {
            'message': 'Endre oppskriften', 'revision': 1, 'provider_id': other_provider.pk,
        }, content_type='application/json')
        self.assertEqual(response.json(), {'error': 'provider_changed'})
        self.assertEqual(self.completion.call_count, 1)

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


def save_draft_fixture(owner, space):
    return RecipeDraft.objects.create(owner=owner, space=space, preview={
        'title': 'Kraft', 'yield_amount': '2', 'yield_unit': 'liter',
        'ingredients': [
            {'name': 'bein', 'amount': '1,5', 'unit': 'kg', 'amount_text': '', 'note': ''},
            {'name': 'løk', 'amount': None, 'unit': 'stk', 'amount_text': '1–2', 'note': 'Grovhakket'},
            {'name': 'salt', 'amount': None, 'unit': '', 'amount_text': 'etter smak', 'note': ''},
        ],
        'instructions': ['Brun beina.', 'La småkoke i 2 timer.'],
        'notes': 'Start med 4 liter vann.',
    })


class RecipeDraftSaveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user('cook')
        cls.other_user = get_user_model().objects.create_user('other-cook')
        cls.space = Space.objects.create(name='Kitchen', created_by=cls.owner)
        cls.other_space = Space.objects.create(name='Other kitchen', created_by=cls.owner)
        group, _ = Group.objects.get_or_create(name='user')
        cls.membership = UserSpace.objects.create(user=cls.owner, space=cls.space, active=True)
        cls.membership.groups.add(group)
        cls.other_membership = UserSpace.objects.create(user=cls.owner, space=cls.other_space)
        cls.other_membership.groups.add(group)
        UserSpace.objects.create(user=cls.other_user, space=cls.space, active=True).groups.add(group)
        cls.draft = save_draft_fixture(cls.owner, cls.space)
        cls.url = reverse('nor_kitchen:draft-save', args=[cls.draft.pk])
        cls.detail_url = reverse('nor_kitchen:draft-detail', args=[cls.draft.pk])

    def setUp(self):
        self.client.force_login(self.owner)

    def save(self, revision=1):
        return self.client.post(self.url, {'revision': revision}, content_type='application/json')

    def test_explicit_save_creates_native_recipe_and_retries_return_same_id(self):
        with scope(space=self.space):
            food = Food.objects.create(name='Kraftbein', plural_name='BEIN', space=self.space)
            unit = Unit.objects.create(name='kilogram', plural_name='KG', space=self.space)
        with scope(space=self.other_space):
            Food.objects.create(name='løk', space=self.other_space)
            Unit.objects.create(name='stk', space=self.other_space)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.get(self.detail_url).status_code, 200)
        self.assertFalse(Recipe._base_manager.exists())

        response = self.save()
        self.assertEqual(response.status_code, 201, response.content)
        recipe_id = response.json()['recipe_id']
        retry = self.save()
        self.assertEqual(retry.status_code, 200, retry.content)
        self.assertEqual(retry.json(), response.json())
        self.assertEqual(self.save(revision=2).json(), {'error': 'draft_changed'})
        self.assertEqual(Recipe._base_manager.count(), 1)

        self.client.logout()
        self.client.force_login(self.owner)
        api_response = self.client.get(f'/api/recipe/{recipe_id}/')
        self.assertEqual(api_response.status_code, 200, api_response.content)
        self.assertEqual(api_response.json()['servings'], 2)
        self.assertEqual(api_response.json()['servings_text'], 'liter')
        self.assertEqual(self.client.get(self.detail_url).json()['saved_recipe_id'], recipe_id)
        edit = self.client.post(self.detail_url, {'revision': 1}, content_type='application/json')
        self.assertEqual(edit.json(), {'error': 'draft_saved'})

        with scope(space=self.space):
            recipe = Recipe.objects.get(pk=recipe_id)
            self.assertEqual(recipe.created_by, self.owner)
            self.assertTrue(recipe.internal)
            self.assertEqual(recipe.description, 'Start med 4 liter vann.')
            first, second = recipe.steps.all()
            self.assertEqual([first.instruction, second.instruction], self.draft.preview['instructions'])
            bones, onion, salt = first.ingredients.all()
            self.assertEqual((bones.food, bones.unit, bones.amount), (food, unit, Decimal('1.5')))
            self.assertEqual((onion.food.space, onion.unit.space), (self.space, self.space))
            self.assertTrue(onion.no_amount)
            self.assertEqual(onion.note, '1–2 stk — Grovhakket')
            self.assertTrue(salt.no_amount)
            self.assertEqual(salt.note, 'etter smak')
            self.assertFalse(second.ingredients.exists())
            recipe.delete()
        self.assertEqual(self.save().status_code, 410)
        self.assertFalse(Recipe._base_manager.exists())

    def test_save_requires_owner_active_space_membership_and_csrf(self):
        self.client.logout()
        self.assertEqual(self.save().status_code, 302)
        self.client.force_login(self.other_user)
        self.assertEqual(self.save().status_code, 404)

        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.owner)
        self.assertEqual(self.save().status_code, 403)
        csrf = self.client.get(reverse('nor_kitchen:index')).cookies['csrftoken'].value
        UserSpace.objects.filter(pk=self.membership.pk).update(active=False)
        UserSpace.objects.filter(pk=self.other_membership.pk).update(active=True)
        response = self.client.post(self.url, {'revision': 1}, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 404)
        self.other_membership.groups.clear()
        response = self.client.post(self.url, {'revision': 1}, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Recipe._base_manager.exists())

    def test_invalid_draft_can_be_corrected_and_saved(self):
        initial = self.draft.preview
        RecipeDraft.objects.filter(pk=self.draft.pk).update(preview={**initial, 'yield_amount': '2,5'})
        response = self.save()
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('servings', response.json()['details'])
        self.assertFalse(Recipe._base_manager.exists())
        self.assertEqual(self.client.get(self.detail_url).json()['preview']['yield_amount'], '2,5')

        RecipeDraft.objects.filter(pk=self.draft.pk).update(
            preview={**initial, 'yield_amount': '2500', 'yield_unit': 'ml'}, revision=2,
        )
        self.assertEqual(self.save().status_code, 409)
        self.assertEqual(self.save(revision=2).status_code, 201)

    def test_native_write_failure_rolls_back_everything_and_leaves_draft(self):
        def fail_after_create(request, draft):
            create_native_recipe(request, draft)
            raise ValidationError('Recipe save failed.')

        initial = self.client.get(self.detail_url).json()
        with patch('recipes.plugins.nor_kitchen.views.create_native_recipe', side_effect=fail_after_create):
            self.assertEqual(self.save().status_code, 400)
        self.assertEqual(self.client.get(self.detail_url).json(), initial)
        for model in (Recipe, Step, Ingredient, Food, Unit):
            self.assertFalse(model._base_manager.exists(), model.__name__)
        self.assertEqual(self.save().status_code, 201)


class ConcurrentRecipeDraftSaveTests(TransactionTestCase):
    def test_parallel_saves_create_one_recipe(self):
        if not connection.features.has_select_for_update:
            self.skipTest('Requires row-level locking.')
        owner = get_user_model().objects.create_user('cook')
        space = Space.objects.create(name='Kitchen', created_by=owner)
        group, _ = Group.objects.get_or_create(name='user')
        UserSpace.objects.create(user=owner, space=space, active=True).groups.add(group)
        draft = save_draft_fixture(owner, space)
        url = reverse('nor_kitchen:draft-save', args=[draft.pk])
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(owner)
        ready = Barrier(2, timeout=10)

        def save(client):
            try:
                ready.wait()
                response = client.post(url, {'revision': 1}, content_type='application/json')
                return response.status_code, response.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = executor.map(save, clients)
        self.assertCountEqual([first[0], second[0]], [200, 201])
        self.assertEqual(first[1], second[1])
        self.assertEqual(Recipe._base_manager.count(), 1)


class ChatPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('page-cook')
        space = Space.objects.create(name='Page kitchen', created_by=cls.user)
        UserSpace.objects.create(user=cls.user, space=space, active=True).groups.add(
            Group.objects.get_or_create(name='user')[0],
        )

    def test_anonymous_user_is_sent_to_login(self):
        response = self.client.get(reverse('nor_kitchen:index'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response['Location'])

    def test_signed_in_user_gets_phone_chat_page_and_csrf_cookie(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('nor_kitchen:index'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('csrftoken', response.cookies)
        self.assertIn('no-store', response['Cache-Control'])
        html = response.content.decode()
        self.assertIn('width=device-width', html)
        self.assertIn('/nor/drafts/', html)
        self.assertNotIn('api_key', html)
