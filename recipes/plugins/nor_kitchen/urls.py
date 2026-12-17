from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.urls import path
from django.views.decorators.csrf import ensure_csrf_cookie

from .views import recipe_draft, save_recipe_draft


@ensure_csrf_cookie
def index(request):
    return HttpResponse('NOR Kitchen', content_type='text/plain')


app_name = 'nor_kitchen'
urlpatterns = [
    path('', login_required(index), name='index'),
    path('drafts/', recipe_draft, name='draft-create'),
    path('drafts/<uuid:draft_id>/save/', save_recipe_draft, name='draft-save'),
    path('drafts/<uuid:draft_id>/', recipe_draft, name='draft-detail'),
]
