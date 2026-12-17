from django.db import IntegrityError, transaction
from django.http import JsonResponse
from rest_framework.exceptions import ValidationError

from .models import RecipeDraft, ShefTurn
from .paperclip import Paperclip, PaperclipError
from .save import saveable_preview
from .serializers import ShefAbandonSerializer, ShefSaveSerializer, ShefTurnSerializer
from .shef import CHAT_ABANDONED, EMPTY_PREVIEW, can_abandon, current_turn, deliver, poll, snapshot


def error(code, status):
    return JsonResponse({'error': code}, status=status)


def shef_client(request, draft=None):
    try:
        client = Paperclip.load()
    except PaperclipError:
        return None, error('provider_unavailable', 503)
    if not client.allows(request):
        return None, error('provider_forbidden', 403)
    if draft and str(draft.shef_agent_id) != client.agent_id:
        return None, error('provider_unavailable', 503)
    return client, None


def response(draft, status=200, transport_error=None):
    draft.refresh_from_db()
    return JsonResponse({
        'id': draft.pk, 'revision': draft.revision, 'preview': draft.preview, 'questions': draft.questions,
        'saved_recipe_id': draft.saved_recipe_id, **snapshot(draft, transport_error),
    }, status=status)


def update_from_shef(client, draft, turn=None, status=200):
    try:
        if turn and turn.attempted_at is None:
            draft = deliver(client, draft, turn)
        poll(client, draft)
    except PaperclipError:
        return response(draft, status, 'paperclip_unavailable')
    return response(draft, status)


def read_shef(request, draft):
    client, failure = shef_client(request, draft)
    if failure:
        return failure
    return update_from_shef(client, draft)


def submit_shef_turn(request, draft, data):
    client, failure = shef_client(request, draft)
    if failure:
        return failure
    serializer = ShefTurnSerializer(data=data)
    if not serializer.is_valid():
        return error('invalid_turn', 400)
    turn_id = serializer.validated_data['request_id']
    revision = serializer.validated_data.get('revision')
    payload = {'message': serializer.validated_data['message']}
    if draft is None and revision is not None:
        return error('unexpected_revision', 400)
    if draft is not None and revision is None:
        return error('revision_required', 400)

    try:
        with transaction.atomic():
            if draft is None:
                draft, created = RecipeDraft.objects.select_for_update().get_or_create(pk=turn_id, defaults={
                    'owner': request.user, 'space': request.space, 'preview': EMPTY_PREVIEW,
                    'provider': 'shef', 'shef_agent_id': client.agent_id,
                })
                if (draft.owner_id != request.user.pk or draft.space_id != request.space.pk
                        or draft.provider != 'shef' or str(draft.shef_agent_id) != client.agent_id):
                    return error('draft_not_found', 404)
                expected_revision = 1
            else:
                draft = RecipeDraft.objects.select_for_update().get(pk=draft.pk)
                created = False
                expected_revision = revision + 1

            turn = draft.shef_turns.filter(pk=turn_id).first()
            if turn:
                if turn.kind != 'chat' or turn.payload != payload or turn.revision != expected_revision:
                    return error('request_id_conflict', 409)
            else:
                if not created:
                    if draft.revision != revision:
                        return error('draft_changed', 409)
                    active = current_turn(draft)
                    if active.kind == 'save' and (draft.saved_recipe_id or not active.reply_id):
                        return error('draft_closed', 409)
                    if active.reply_id is None and active.error != CHAT_ABANDONED:
                        return error('turn_pending', 409)
                    draft.revision = expected_revision
                    draft.save(update_fields=['revision'])
                turn = draft.shef_turns.create(pk=turn_id, kind='chat', revision=expected_revision, payload=payload)
    except IntegrityError:
        if not ShefTurn.objects.filter(pk=turn_id).exists():
            raise
        return error('request_id_conflict', 409)
    return update_from_shef(client, draft, turn, 201 if created else 200)


def submit_shef_save(request, draft, data):
    client, failure = shef_client(request, draft)
    if failure:
        return failure
    serializer = ShefSaveSerializer(data=data)
    if not serializer.is_valid():
        return error('invalid_save', 400)
    command = serializer.validated_data['command']
    reply_id = str(serializer.validated_data['reply_id'])
    try:
        with transaction.atomic():
            draft = RecipeDraft.objects.select_for_update().get(pk=draft.pk)
            if draft.revision != serializer.validated_data['revision']:
                return error('draft_changed', 409)
            turn = current_turn(draft)
            if turn.kind == 'save':
                if turn.payload['reviewed_reply_id'] != reply_id:
                    return error('draft_changed', 409)
                if turn.payload['command'] != command:
                    return error('draft_closed', 409)
            else:
                if turn.error == CHAT_ABANDONED:
                    return error('invalid_draft', 400)
                if turn.reply_id is None:
                    return error('turn_pending', 409)
                if str(turn.reply_id) != reply_id:
                    return error('draft_changed', 409)
                if turn.error:
                    return error('invalid_draft', 400)
                if draft.shef_turns.filter(kind='save').exclude(error='save_failed').exists():
                    return error('save_unresolved', 409)
                saveable_preview(draft)
                turn = draft.shef_turns.create(kind='save', revision=draft.revision, payload={
                    'command': command, 'preview': draft.preview, 'reviewed_reply_id': reply_id,
                })
    except ValidationError as exc:
        return JsonResponse({'error': 'invalid_draft', 'details': exc.detail}, status=400)

    return update_from_shef(client, draft, turn)


def abandon_shef_turn(request, draft, data):
    _, failure = shef_client(request, draft)
    if failure:
        return failure
    serializer = ShefAbandonSerializer(data=data)
    if not serializer.is_valid():
        return error('invalid_turn', 400)

    with transaction.atomic():
        draft = RecipeDraft.objects.select_for_update().get(pk=draft.pk)
        turn = current_turn(draft)
        if draft.revision != serializer.validated_data['revision'] or turn.pk != serializer.validated_data['request_id']:
            return error('draft_changed', 409)
        if turn.error != CHAT_ABANDONED:
            if not can_abandon(turn):
                return error('turn_not_abandonable', 409)
            turn.error = CHAT_ABANDONED
            turn.save(update_fields=['error'])
    return response(draft)
