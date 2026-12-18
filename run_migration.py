import os
import sys

# Add the project directory to path
project_dir = r"C:\Users\makhf\OneDrive\Desktop\Rammonte USA\rammonte_usa"
sys.path.insert(0, project_dir)

# Set up Django environment
os.chdir(project_dir)
os.environ['DJANGO_SETTINGS_MODULE'] = 'rammonte_usa.settings'

import django
django.setup()

from django.core.management import call_command

# Apply the videos migrations
call_command('migrate', '--app', 'videos')
print('Migration applied successfully')
