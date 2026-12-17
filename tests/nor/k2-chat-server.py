"""Run with manage.py shell in a disposable instance: serves Tandoor with a scripted model.

Env: K2_PORT, K2_PASSWORD_FILE. The model is replaced in-process, so no provider call
is made and no key is needed. Never use this against real data.
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.conf import settings
from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.servers.basehttp import run
from django.core.wsgi import get_wsgi_application
from django.views.static import serve
from django_scopes import scopes_disabled
from litellm import ModelResponse

from cookbook.models import AiProvider, Space, UserSpace

PORT = os.environ['K2_PORT']
PASSWORD = open(os.environ['K2_PASSWORD_FILE']).read().strip()

with scopes_disabled():
    user = get_user_model().objects.create_user('k2-cook', password=PASSWORD)
    space = Space.objects.create(name='K2 kitchen', created_by=user, household_setup_completed=True)
    membership = UserSpace.objects.create(user=user, space=space, active=True)
    membership.groups.add(Group.objects.get_or_create(name='user')[0])
    AiProvider.objects.create(name='Scripted model', space=space, api_key='not-a-key', model_name='openai/gpt-4o')

PREVIEW = {
    'title': 'Kraft',
    'yield_amount': None,
    'yield_unit': 'ml',
    'ingredients': [
        {'name': 'bein', 'amount': None, 'unit': 'kg', 'amount_text': '1–2', 'note': ''},
        {'name': 'salt', 'amount': None, 'unit': '', 'amount_text': 'etter smak', 'note': 'Smak til på slutten.'},
        {'name': 'løk', 'amount': None, 'unit': '', 'amount_text': '', 'note': ''},
    ],
    'instructions': ['Brun beina.', 'La småkoke i 2 timer.'],
    'notes': 'Start med 4 liter vann.',
}


def scripted(**kwargs):
    # The user message is JSON {"previous": ..., "message": ...}; answer by round.
    sent = json.loads(kwargs['messages'][-1]['content'])
    result = {'preview': json.loads(json.dumps(PREVIEW)), 'questions': []}
    if sent['previous'] is not None:
        result['preview']['yield_amount'] = '2500'
        result['preview']['ingredients'][2]['amount'] = '2'
        result['preview']['ingredients'][2]['unit'] = 'stk'
    return ModelResponse(
        model='gpt-4o',
        choices=[{'index': 0, 'message': {'role': 'assistant', 'content': json.dumps(result, ensure_ascii=False)}}],
        usage={'prompt_tokens': 10, 'completion_tokens': 20, 'total_tokens': 30},
    )


class RootStaticHandler(StaticFilesHandler):
    # nginx serves the collected, hashed files in the real image; do the same here.
    def serve(self, request):
        return serve(request, self.file_path(request.path), document_root=settings.STATIC_ROOT)


with patch('recipes.plugins.nor_kitchen.provider.completion', side_effect=scripted):
    print('K2 scripted-model server ready', flush=True)
    run('127.0.0.1', int(PORT), RootStaticHandler(get_wsgi_application()), threading=True)
