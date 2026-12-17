from decimal import Decimal

from django.utils.translation import gettext as _
from rest_framework import serializers


class MetricAmountField(serializers.DecimalField):
    def __init__(self):
        super().__init__(
            max_digits=15, decimal_places=6, min_value=Decimal('0.000001'), allow_null=True, coerce_to_string=True,
        )

    def to_internal_value(self, data):
        if isinstance(data, str):
            data = data.replace(',', '.')
        return super().to_internal_value(data)


class IngredientSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    amount = MetricAmountField()
    unit = serializers.CharField(max_length=64, allow_blank=True)
    amount_text = serializers.CharField(max_length=128, allow_blank=True)
    note = serializers.CharField(max_length=500, allow_blank=True)

    def validate(self, attrs):
        if attrs['amount'] is not None and attrs['amount_text']:
            raise serializers.ValidationError('Use either a numeric amount or amount text.')
        return attrs


class PreviewSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=128, allow_blank=True)
    yield_amount = MetricAmountField()
    yield_unit = serializers.CharField(max_length=64, allow_blank=True)
    ingredients = IngredientSerializer(many=True, max_length=100)
    instructions = serializers.ListField(child=serializers.CharField(max_length=4000), max_length=50)
    notes = serializers.CharField(max_length=4000, allow_blank=True)


class DraftResultSerializer(serializers.Serializer):
    preview = PreviewSerializer()
    questions = serializers.ListField(child=serializers.CharField(max_length=500), max_length=100)

    def validate(self, attrs):
        preview = attrs['preview']
        required_questions = []
        if preview['yield_amount'] is None or not preview['yield_unit']:
            required_questions.append(_('How much does the finished recipe make, and in what unit?'))
        for ingredient in preview['ingredients']:
            if ingredient['amount'] is None and not ingredient['amount_text']:
                required_questions.append(_('How much %(ingredient)s do you use?') % {'ingredient': ingredient['name']})

        questions = attrs['questions']
        questions.extend(question for question in dict.fromkeys(required_questions) if question not in questions)
        return attrs


class TurnSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=8000)
    provider_id = serializers.IntegerField(min_value=1, max_value=2147483647)
    revision = serializers.IntegerField(min_value=1, max_value=2147483646, required=False)


class SaveSerializer(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, max_value=2147483647)


class ShefTurnSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=8000)
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=1, max_value=2147483646, required=False)


class ShefSaveSerializer(SaveSerializer):
    reply_id = serializers.UUIDField()
    command = serializers.ChoiceField(choices=['save', 'archive'])


class ShefAbandonSerializer(SaveSerializer):
    request_id = serializers.UUIDField()
