from django.contrib import admin
from .models import *

admin.site.register(Managers_db)
admin.site.register(ServiceCentre_db)
admin.site.register(Category_db)
admin.site.register(Service_db)
admin.site.register(Store_db)
admin.site.register(CollectionPoint_db)
admin.site.register(Customer_db)
admin.site.register(Scanner_db)
admin.site.register(ServiceOrder_db)
admin.site.register(ServiceOrderItem_db)
admin.site.register(ServiceOrderMedia_db)
admin.site.register(OrderStatusLog_db)
admin.site.register(CallLog_db)
admin.site.register(PaymentTransaction_db)
admin.site.register(ServiceOrderReview_db)
admin.site.register(SupportMessage_db)
admin.site.register(ContactEnquiry_db)
admin.site.register(SCStatusUpdate_db)
admin.site.register(OrderRefund_db)
admin.site.register(ActivityLog_db)

# Register your models here.