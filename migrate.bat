@echo off
cd "C:\Users\makhf\OneDrive\Desktop\Rammonte USA\rammonte_usa"
call .venv\Scripts\activate
python manage.py makemigrations videos
python manage.py migrate
echo Migrations applied successfully
pause
