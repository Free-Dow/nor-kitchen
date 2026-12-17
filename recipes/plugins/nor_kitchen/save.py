from django.utils.translation import gettext as _
from rest_framework.exceptions import ValidationError

from cookbook.serializer import RecipeSerializer

from .serializers import DraftResultSerializer


def native_ingredient(ingredient, order):
    amount = ingredient['amount']
    amount_note = ' '.join(filter(None, (ingredient['amount_text'], ingredient['unit']))) if amount is None else ''
    note = ' — '.join(filter(None, (amount_note, ingredient['note'])))
    return {
        'food': {'name': ingredient['name']},
        'unit': {'name': ingredient['unit']} if ingredient['unit'] else None,
        'amount': str(amount or 0),
        'no_amount': amount is None,
        'note': note,
        'order': order,
    }


def saveable_preview(draft):
    result = DraftResultSerializer(data={'preview': draft.preview, 'questions': draft.questions})
    result.is_valid(raise_exception=True)
    preview = result.validated_data['preview']
    yield_amount = preview['yield_amount']
    if result.validated_data['questions']:
        raise ValidationError({'questions': result.validated_data['questions']})
    if yield_amount != yield_amount.to_integral_value():
        raise ValidationError({'servings': _('Use an equivalent whole-number yield and confirm it in the draft.')})
    if not preview['instructions'] or not preview['ingredients']:
        raise ValidationError({'preview': _('Add ingredients and instructions before saving.')})

    return preview


def create_native_recipe(request, draft):
    preview = saveable_preview(draft)
    steps = [
        {'instruction': instruction, 'order': order, 'ingredients': []}
        for order, instruction in enumerate(preview['instructions'])
    ]
    # The draft has a recipe-wide ingredient list, so attach it once.
    steps[0]['ingredients'] = [
        native_ingredient(ingredient, order) for order, ingredient in enumerate(preview['ingredients'])
    ]
    recipe = RecipeSerializer(context={'request': request}, data={
        'name': preview['title'],
        'servings': int(preview['yield_amount']),
        'servings_text': preview['yield_unit'],
        'internal': True,
        'description': preview['notes'],
        'steps': steps,
    })
    recipe.is_valid(raise_exception=True)
    return recipe.save()
