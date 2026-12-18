import os
import sys

# Set up Django environment
os.chdir(r'C:\Users\makhf\OneDrive\Desktop\Rammonte USA\rammonte_usa')
os.environ['DJANGO_SETTINGS_MODULE'] = 'rammonte_usa.settings'

# Add the project directory to Python path
if r'C:\Users\makhf\OneDrive\Desktop\Rammonte USA\rammonte_usa' not in sys.path:
    sys.path.insert(0, r'C:\Users\makhf\OneDrive\Desktop\Rammonte USA\rammonte_usa')

# Import and setup Django
import django
django.setup()

# Apply migrations
from django.core.management import call_command
call_command('migrate', 'videos')
print('Migration applied successfully')
