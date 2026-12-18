import os
import sys

# Set up Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'rammonte_usa.settings')

import django
django.setup()

from django.core.management import call_command

# Create the migration
call_command('makemigrations', 'videos')

print("Migration created successfully")
