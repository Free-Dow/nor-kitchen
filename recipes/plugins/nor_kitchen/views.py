import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods
from rest_framework.exceptions import ValidationError

from cookbook.helper.ai_helper import can_perform_ai_request
from cookbook.helper.permission_helper import has_group_permission
from cookbook.models import AiProvider, Recipe

from .models import RecipeDraft
from .provider import DraftProviderError, refine_preview
from .save import create_native_recipe
from .serializers import SaveSerializer, TurnSerializer
from .shef_views import abandon_shef_turn, read_shef, shef_client, submit_shef_save, submit_shef_turn


def error(code, status):
    return JsonResponse({'error': code}, status=status)


def draft_response(draft, status=200):
    return JsonResponse({
        'id': draft.pk,
        'revision': draft.revision,
        'preview': draft.preview,
        'questions': draft.questions,
        'saved_recipe_id': draft.saved_recipe_id,
    }, status=status)


def read_json(request):
    if request.content_type != 'application/json':
        return None, error('json_required', 415)
    try:
        body = request.body
        if len(body) > 65536:
            return None, error('request_too_large', 413)
        return json.loads(body), None
    except RequestDataTooBig:
        return None, error('request_too_large', 413)
    except (ValueError, RecursionError):
        return None, error('invalid_json', 400)


@transaction.non_atomic_requests
@never_cache
@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def recipe_draft(request, draft_id=None):
    if request.method == 'GET' and draft_id is None:
        return error('method_not_allowed', 405)
    if not getattr(request, 'space', None) or not has_group_permission(request, ('user',), no_cache=True):
        return error('space_access_required', 403)

    drafts = RecipeDraft.objects.filter(owner=request.user, space=request.space)
    draft = None
    if draft_id is not None:
        draft = drafts.filter(pk=draft_id).first()
        if draft is None:
            return error('draft_not_found', 404)
        if request.method == 'GET':
            return read_shef(request, draft) if draft.provider == 'shef' else draft_response(draft)
        if draft.provider == 'direct' and draft.saved_recipe_id is not None:
            return error('draft_saved', 409)

    data, failure = read_json(request)
    if failure is not None:
        return failure

    if not isinstance(data, dict):
        return error('invalid_turn', 400)
    selection = data.get('provider')
    if draft and (selection == 'shef') != (draft.provider == 'shef'):
        return error('provider_changed', 409)
    if data.get('action') == 'abandon':
        if draft is None or draft.provider != 'shef':
            return error('invalid_turn', 400)
        return abandon_shef_turn(request, draft, data)
    if selection == 'shef':
        return submit_shef_turn(request, draft, data)
    if selection not in (None, 'direct'):
        return error('invalid_turn', 400)

    turn = TurnSerializer(data=data)
    if not turn.is_valid():
        return error('invalid_turn', 400)
    revision = turn.validated_data.get('revision')
    if draft is not None and revision is None:
        return error('revision_required', 400)
    if draft is None and revision is not None:
        return error('unexpected_revision', 400)
    if draft is not None and revision != draft.revision:
        return error('draft_changed', 409)

    provider_id = turn.validated_data['provider_id']
    if draft and draft.ai_provider_id not in (None, provider_id):
        return error('provider_changed', 409)
    provider = AiProvider.objects.filter(pk=provider_id).filter(
        Q(space=request.space) | Q(space__isnull=True),
    ).first()
    if provider is None or not can_perform_ai_request(request.space):
        return error('provider_unavailable', 503)

    previous = {'preview': draft.preview, 'questions': draft.questions} if draft else None
    try:
        result = refine_preview(request, provider, previous, turn.validated_data['message'])
    except DraftProviderError:
        return error('provider_failed', 502)

    if draft is None:
        draft = drafts.create(owner=request.user, space=request.space, ai_provider_id=provider_id, **result)
        return draft_response(draft, status=201)

    if not drafts.filter(pk=draft.pk, revision=revision, saved_recipe_id__isnull=True).update(revision=revision + 1, ai_provider_id=provider_id, **result):
        return error('draft_changed', 409)
    draft.revision = revision + 1
    draft.preview = result['preview']
    draft.questions = result['questions']
    return draft_response(draft)


@transaction.non_atomic_requests
@never_cache
@login_required
@csrf_protect
@require_http_methods(['POST'])
def save_recipe_draft(request, draft_id):
    if not getattr(request, 'space', None) or not has_group_permission(request, ('user',), no_cache=True):
        return error('space_access_required', 403)

    data, failure = read_json(request)
    if failure is not None:
        return failure
    candidate = RecipeDraft.objects.filter(pk=draft_id, owner=request.user, space=request.space).first()
    if candidate is None:
        return error('draft_not_found', 404)
    if candidate.provider == 'shef':
        return submit_shef_save(request, candidate, data)

    save = SaveSerializer(data=data)
    if not save.is_valid():
        return error('invalid_save', 400)

    try:
        with transaction.atomic():
            draft = RecipeDraft.objects.select_for_update().filter(
                pk=draft_id, owner=request.user, space=request.space,
            ).first()
            if draft is None:
                return error('draft_not_found', 404)
            if save.validated_data['revision'] != draft.revision:
                return error('draft_changed', 409)
            if draft.saved_recipe_id is not None:
                if not Recipe.objects.filter(pk=draft.saved_recipe_id, space=request.space).exists():
                    return error('saved_recipe_missing', 410)
                return JsonResponse({'recipe_id': draft.saved_recipe_id})

            recipe = create_native_recipe(request, draft)
            draft.saved_recipe_id = recipe.pk
            draft.save(update_fields=['saved_recipe_id'])
    except ValidationError as exc:
        return JsonResponse({'error': 'invalid_draft', 'details': exc.detail}, status=400)

    return JsonResponse({'recipe_id': recipe.pk}, status=201)


@never_cache
@login_required
@require_GET
def draft_providers(request):
    if not getattr(request, 'space', None) or not has_group_permission(request, ('user',), no_cache=True):
        return error('space_access_required', 403)
    client, _ = shef_client(request)
    return JsonResponse({'shef': client is not None})
