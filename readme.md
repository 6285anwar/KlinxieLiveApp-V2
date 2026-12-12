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


# 08-12-2026

# templates
templates/servicecentre/sc_all_orders.html
templates/servicecentre/sc_collection_points.html
templates/servicecentre/sc_cp_orders.html
templates/servicecentre/sc_customer_report.html
templates/servicecentre/sc_customers.html
templates/servicecentre/sc_home.html
templates/servicecentre/sc_order_detail.html
templates/servicecentre/sc_order_report.html
templates/servicecentre/sc_product_report.html
templates/servicecentre/sc_profile.html
templates/servicecentre/sc_review_detail.html
templates/servicecentre/sc_reviews.html
templates/servicecentre/sc_service_report.html
templates/servicecentre/sc_store_orders.html
templates/servicecentre/sc_stores.html
templates/servicecentre/status_video_upload.html

# views

servicecentre/views.py
    sc_delete_status_video()
    sc_all_orders()
    sc_status_video_upload()
    sc_store_detail()

servicecentre/urls.py
    path('delete-status-video/<int:pk>/',views.sc_delete_status_video,name='sc_delete_status_video'),
shoelaundry/settings.py

# 09-12-2026
app/models.py
ServiceOrder_db()

servicecentre/views.py
sc_order_detail()

templates/servicecentre/sc_home.html
templates/servicecentre/sc_order_detail.html

# 10-12-2026
update service centre order bill
Add Extra charge reason
Update print bill Script
templates/servicecentre/sc_order_detail.html

Update collection point order
hide delivery details and add delivey address on customer information
http://127.0.0.1:8000/cp-scan/CP001/order/new/?tag=TAG-036
templates/cp/cp_qr_new_order.html

Add bill print store order detils
http://127.0.0.1:8000/store/orders/ORD00079/
store_order_detail.html

Hide delivery method from order details 
templates/store/store_order_detail.htm

# 12-12-2026

templates/servicecentre/sc_order_detail.html
templates/servicecentre/sc_scan.html
templates/store/store_order_detail.html
templates/store/store_scan.html