# 30-12-2026
>>servicecentre/views.py
def sc_status_video_upload(request, token):
>>app/views.py
def order_detail(request, order_id):

>>templates
templates/order_list.html
templates/order_list.html


* Pending Task – India Post Delivery
------------------------------------------
" The India Post Delivery section on the Service Centre Order Detail page currently redirects to a separate page displaying the From and To addresses. This section needs to be updated later."



# 26-12-2026 & 28-12-2026 (coupon updates)
Add templates
templates/admin/admin_coupons.html

>>app/models.py
class DiscountCoupon_db(models.Model):
class CouponUsage_db(models.Model):
class ServiceOrder_db(models.Model):

>>shoe_admin/urls.py
>>shoe_admin/views.py
>>store/views.py
>>servicecentre/views.py
>>app/views.py
>>collectionpoint/views.py
updated
templates/store/store_order_form.html
templates/store/store_order_detail.html
templates/servicecentre/sc_order_detail.html
templates/order_detail.html
templates/cp/cp_qr_new_order.html
templates/admin/admin_order_detail.html
templates/admin/admin_order_detail.html
templates/admin/admin_navbar.html

# 21-12-2026 & 22-12-2026
>>app/modals.py
SCStatusUpdate_db
SCStatusVideo_db
ServiceOrder_db
>>app/views.py
def build_steps(order):
>>servicecentre
def sc_create_status_video_token(request, pk):
def sc_status_video_upload(request, token):
def sc_order_detail(request, pk):

templates/servicecentre/sc_order_detail.html
templates/store/store_order_detail.html
templates/order_detail.html
templates/admin/admin_order_detail.html

# 18-12-2026 & 19-12-206
>>app/models.py
<!-- Updated -->
class ExtraCharge_db(models.Model): (put below the product_db)
<!-- new Added -->
class ProductCategory_db(models.Model):
class Product_db(models.Model):
class GSTSettings(models.Model):


>>app/admin.py<!-- Updated -->
>>app/views.py
<!-- Updated -->
order_detail()
razorpay_verify()

>>collectionpoin/views.py
<!-- Updated -->
def cp_scan_payment_create(request):
def cp_qr_new_order(request, cp_code):
<!-- new Added -->
def calculate_business_gst(base_amount):

>>servicecentre/urls.py
<!-- new Added -->
path('categories/', views.sc_categories, name='sc_categories'),
path('products/', views.sc_all_products, name='sc_all_products'),
path('products/<int:pk>/',views.sc_product_detail,name='sc_product_detail'),
path('reports/products/', views.sc_product_reports, name='sc_product_reports'),

>>servicecentre/views.py
<!-- Updated -->
sc_order_detail(request, pk)
<!-- new Added -->
def sc_product_reports(request):
def sc_product_detail(request, pk):
def sc_all_products(request):
def sc_categories(request):

>>shoe_admin/urls.py
<!-- new Added -->
path('product-categories/',views.admin_product_categories,name='admin_product_categories'),
path('admin/all-products/',views.admin_all_products,name='admin_all_products'),
path('admin/product-detail/<int:pk>/',views.admin_product_detail,name='admin_product_detail'),

>>shoe_admin/views.py
<!-- Updated -->
admin_order_detail()
admin_record_payment()
<!-- new Added -->
def admin_product_detail(request, pk):
def admin_all_products(request):
def admin_product_categories(request):
def gst_settings(request):

>>store/views.py
<!-- Updated -->
def store_order_detail(request, order_id):

<!-- Updated -->
templates/admin/admin_navbar.html
templates/admin/admin_order_detail.html
templates/order_detail.html
templates/servicecentre/sc_navbar.html
templates/servicecentre/sc_order_detail.html
templates/store/store_order_detail.html
templates/cp/cp_qr_new_order.html

<!-- new Added -->
>admin
templates/admin/admin_all_products.html
templates/admin/admin_product_categories.html
templates/admin/admin_product_detail.html
templates/admin/admin_gst_settings.html
>service center
templates/servicecentre/sc_all_products.html
templates/servicecentre/sc_categories.html
templates/servicecentre/sc_product_detail.html
templates/servicecentre/sc_product_reports.html




# 12/12/2026
servicecentre/views.py
   def delivery_indiapost(request, order_id):

servicecentre/urls.py
path(
'delivery-indiapost/<str:order_id>/',
views.delivery_indiapost,
name='delivery_indiapost'
      ),

templates/servicecentre
sc_navbar.html
sc_order_detail.html      
add new  html
templates/delivery_indiapost.html




09/12/2026 - 10/12/2026 - 11/12/2026
------------
store/urls.py
shoe_admin/urls.py
shoelaundry/urls.py

app/views.py
store/views.py
shoe_admin/views.py


app/models.py
store_db
ServiceOrder_db
<!-- new added table -->
MonthlyPayout_db


templates/admin
admin_navbar.html
admin_store.html
admin_store_details.html
admin_order_detail.html
<!-- new added pages -->
admin_monthly_payouts.html
admin_paout_details.html


templates/store
store_navbar.html
store_all_orders.html
store_cp_orders.html
store_customer_detail.html
store_customer_report.html
store_customers.html
store_edit_order.html
store_order_detail.html
store_order_form.html
store_order_report.html
store_orders.html
store_reviews.html
store_service_report.html
<!-- new added pages -->
store_payouts.html
store_payout_details.html

templates/cp/
cp_qr_new_order.html

templates/order_detail.html
templates/qr_customer_order.html
templates/dummy_tracking.html


# sanusha updated sections

servicecentre/urls.py
servicecentre/views.py

templates/servicecentre/sc_all_orders.html
templates/servicecentre/sc_collection_points.html
templates/servicecentre/sc_cp_orders.html
templates/servicecentre/sc_customer_report.html
templates/servicecentre/sc_customers.html
templates/servicecentre/sc_home.html
templates/servicecentre/sc_navbar.html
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
       











08/12/2026
------------

# views 
collectionpoint/views.py
  . cp_qr_new_order()
shoe_admin/views.py
  . admin_order_detail()
  . admin_approve_order()
store/views.py
  .store_order_form()


# admin
templates/admin/admin_all_orders.html
templates/admin/admin_categories.html
templates/admin/admin_collection_point.html
templates/admin/admin_cp_orders.html
templates/admin/admin_create_services.html
templates/admin/admin_customer_detail.html
templates/admin/admin_customers.html
templates/admin/admin_enquiries.html
templates/admin/admin_invoices.html
templates/admin/admin_managers.html
templates/admin/admin_navbar.html
templates/admin/admin_order_detail.html
templates/admin/admin_reviews.html
templates/admin/admin_scanners.html
templates/admin/admin_service_center.html
templates/admin/admin_service_centre_detail.html
templates/admin/admin_service_detail.html
templates/admin/admin_settings.html
templates/admin/admin_store.html
templates/admin/admin_store_orders.html
templates/admin/admin_support_messages.html

# cp
templates/cp/cp_qr_new_order.html
templates/cp/cp_qr_landing.html

# store
templates/store/store_navbar.html
templates/store/store_reviews.html
templates/store/store_order_detail.html



