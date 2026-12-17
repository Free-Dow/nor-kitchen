from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from .views import draft_providers, recipe_draft, save_recipe_draft


@never_cache
@ensure_csrf_cookie
def index(request):
    return render(request, 'nor_kitchen/chat.html')


app_name = 'nor_kitchen'
urlpatterns = [
    path('', login_required(index), name='index'),
    path('providers/', draft_providers, name='providers'),
    path('drafts/', recipe_draft, name='draft-create'),
    path('drafts/<uuid:draft_id>/save/', save_recipe_draft, name='draft-save'),
    path('drafts/<uuid:draft_id>/', recipe_draft, name='draft-detail'),
]
