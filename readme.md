1. Template (.html) മാറ്റിയാൽ
sudo systemctl restart klinxie


2. Python files (views.py, models.py, urls.py) മാറ്റിയാൽ
sudo systemctl restart klinxie


3. CSS / JS മാറ്റിയാൽ

Static files source-ൽ മാറ്റം വരുത്തിയ ശേഷം:
cd /var/www/klinxie
source venv/bin/activate
python manage.py collectstatic --noinput
sudo systemctl restart klinxie


4. Database model മാറ്റിയാൽ
cd /var/www/klinxie
source venv/bin/activate
python manage.py makemigrations
python manage.py migrate
sudo systemctl restart klinxie


5. Restart ചെയ്തോ എന്ന് പരിശോധിക്കാൻ
sudo systemctl status klinxie --no-pager


6. Error വന്നാൽ logs പരിശോധിക്കാൻ
sudo journalctl -u klinxie -n 50 --no-pager


പ്രധാന കാര്യം
മാറ്റം	ചെയ്യേണ്ടത്
HTML Template	Restart
views.py / Python	Restart
CSS / JS	collectstatic
Models / Database	makemigrations + migrate + restart
requirements.txt	venv-ൽ pip install -r requirements.txt + restart
settings.py	Restart