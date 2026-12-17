"""Run with manage.py shell against the packaged application."""

from django.apps import apps
from django.db.migrations.loader import MigrationLoader
from django.urls import resolve, reverse

config = apps.get_app_config('nor_kitchen')
assert config.name == 'recipes.plugins.nor_kitchen'

loader = MigrationLoader(None, load=False)
loader.load_disk()
assert 'nor_kitchen' in loader.migrated_apps

assert reverse('nor_kitchen:index') == '/nor/'
assert resolve('/nor/').view_name == 'nor_kitchen:index'
print('NOR Kitchen app, migration package and /nor/ route registered')
