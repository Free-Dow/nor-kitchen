from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.urls import path


def index(request):
    return HttpResponse('NOR Kitchen', content_type='text/plain')


app_name = 'nor_kitchen'
urlpatterns = [
    path('', login_required(index), name='index'),
]
