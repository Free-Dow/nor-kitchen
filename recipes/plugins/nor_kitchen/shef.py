import json
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from cookbook.models import Recipe

from .models import RecipeDraft, ShefTurn
from .paperclip import uuid_value
from .serializers import DraftResultSerializer


CHAT_ABANDONED = 'chat_abandoned'


EMPTY_PREVIEW = {
    'title': '', 'yield_amount': None, 'yield_unit': '', 'ingredients': [], 'instructions': [], 'notes': '',
}


def current_turn(draft):
    return draft.shef_turns.filter(revision=draft.revision).order_by('-kind').first()


def recipe_url(draft):
    if draft.saved_recipe_id and Recipe.objects.filter(pk=draft.saved_recipe_id, space_id=draft.space_id).exists():
        return reverse('index') + f'recipe/{draft.saved_recipe_id}'
    return None


def turn_timed_out(turn):
    return (turn.reply_id is None and turn.attempted_at is not None
            and timezone.now() - turn.attempted_at > timedelta(minutes=2))


def can_abandon(turn):
    return turn.kind == 'chat' and not turn.error and turn_timed_out(turn)


def snapshot(draft, transport_error=None):
    turn = current_turn(draft)
    pending = turn.reply_id is None and turn.error != CHAT_ABANDONED
    error = turn.error or transport_error or None
    if pending and turn_timed_out(turn):
        error = error or ('delivery_uncertain' if turn.comment_id is None else 'reply_timeout')
    url = recipe_url(draft)
    if draft.saved_recipe_id and url is None:
        error = 'saved_recipe_missing'
    return {
        'provider': 'shef',
        'state': 'error' if error else 'pending' if pending else 'saved' if url else 'reply',
        'operation': turn.kind,
        'can_abandon': can_abandon(turn),
        'request_id': turn.pk,
        'reply_id': turn.reply_id,
        'reviewed_reply_id': turn.payload.get('reviewed_reply_id'),
        'reply': turn.reply,
        'error': error,
        'recipe_url': url,
    }


def envelope(turn):
    return json.dumps({
        'protocol': 'nor-kitchen-v1', 'request_id': str(turn.pk), 'kind': turn.kind, **turn.payload,
    }, ensure_ascii=False, sort_keys=True)


def deliver(client, draft, turn):
    # Create has Paperclip idempotency. Persist the validated mapping before sending recipe data.
    if draft.paperclip_issue_id is None:
        with transaction.atomic():
            draft = RecipeDraft.objects.select_for_update().get(pk=draft.pk)
            if draft.paperclip_issue_id is None:
                draft.paperclip_issue_id = client.create_issue(draft.pk)
                draft.save(update_fields=['paperclip_issue_id'])

    # Ordinary comment POST has no guaranteed idempotency. Commit the claim before
    # contacting Paperclip so worker failure and concurrent requests cannot repost.
    if ShefTurn.objects.filter(pk=turn.pk, attempted_at__isnull=True).update(attempted_at=timezone.now()):
        comment_id = client.post_comment(draft.paperclip_issue_id, envelope(turn))
        ShefTurn.objects.filter(pk=turn.pk, comment_id__isnull=True).update(comment_id=comment_id)
    return draft


def process_reply(draft, turn, reply):
    text = reply.get('reply', '')
    if not isinstance(text, str) or len(text) > 8000:
        turn.error = 'invalid_reply'
        return
    if reply.get('kind') == 'error':
        if turn.kind == 'save':
            turn.error = 'save_failed' if reply.get('outcome') == 'no_write' else 'save_uncertain'
        else:
            turn.error = 'reply_failed'
        return
    if turn.kind == 'chat' and reply.get('kind') == 'reply':
        result = DraftResultSerializer(data=reply)
        if result.is_valid():
            draft.preview = result.data['preview']
            draft.questions = result.data['questions']
            turn.reply = text
            return
    if turn.kind == 'save' and reply.get('kind') == 'receipt':
        recipe_id = reply.get('recipe_id')
        if type(recipe_id) is int and 0 < recipe_id < 2**63 and Recipe.objects.filter(
            pk=recipe_id, space_id=draft.space_id,
        ).exists():
            draft.saved_recipe_id = recipe_id
            turn.reply = text
            return
        turn.error = 'invalid_receipt'
        return
    turn.error = 'invalid_reply'


def poll(client, draft):
    if draft.paperclip_issue_id is None:
        return
    turn = current_turn(draft)
    if turn.reply_id or turn.error == CHAT_ABANDONED or turn.attempted_at is None:
        return
    comments = client.comments(draft.paperclip_issue_id)
    with transaction.atomic():
        draft = RecipeDraft.objects.select_for_update().get(pk=draft.pk)
        active = current_turn(draft)
        if active.pk != turn.pk or active.reply_id or active.error == CHAT_ABANDONED:
            return
        turn = active
        if turn.comment_id is None:
            body = envelope(turn)
            for comment in comments:
                turn.comment_id = client.relay_comment_id(draft.paperclip_issue_id, comment, body)
                if turn.comment_id:
                    turn.save(update_fields=['comment_id'])
                    break
        if turn.comment_id is None:
            return
        for comment in comments:
            reply_id = uuid_value(comment.get('id'))
            body = comment.get('body')
            if (reply_id is None or comment.get('authorAgentId') != str(draft.shef_agent_id)
                    or not isinstance(body, str) or ShefTurn.objects.filter(reply_id=reply_id).exists()):
                continue
            try:
                reply = json.loads(body)
            except (ValueError, RecursionError):
                continue
            if (not isinstance(reply, dict) or reply.get('protocol') != 'nor-kitchen-v1'
                    or reply.get('request_id') != str(turn.pk)):
                continue
            process_reply(draft, turn, reply)
            turn.reply_id = reply_id
            turn.save(update_fields=['reply_id', 'reply', 'error'])
            draft.save(update_fields=['preview', 'questions', 'saved_recipe_id'])
            return
