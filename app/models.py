from django.db import models
from django.utils.text import slugify
from django.utils import timezone
import uuid
READY_DELIVERY_METHOD_CHOICES = [
        ('service_centre_pickup', 'Service Centre Pickup'),
        ('india_post_pickup', 'India Post Pickup'),
    ]
class Managers_db(models.Model):
    manager_id = models.CharField(max_length=150)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)
    address = models.TextField(blank=True, null=True)
    date_of_birth = models.DateField(blank=True, null=True)
    status = models.CharField(
        max_length=10,
        choices=[('active', 'Active'), ('inactive', 'Inactive')],
        default='active'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    permissions = models.TextField(blank=True, null=True)
    def __str__(self):
        return self.full_name

class ServiceCentre_db(models.Model):
    service_centre_code = models.CharField(max_length=150, unique=True)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    operator_full_name = models.CharField(max_length=150)
    operator_phone = models.CharField(max_length=15)
    operator_email = models.EmailField(unique=True)
    service_centre_name = models.CharField(max_length=150, blank=True, null=True)
    location = models.CharField(max_length=150)
    pincode = models.CharField(max_length=10, blank=True, null=True) 
    address = models.TextField(blank=True, null=True)
    status = models.CharField(
        max_length=10,
        choices=[('active', 'Active'), ('inactive', 'Inactive')],
        default='active'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.service_centre_name or self.service_centre_code

class Category_db(models.Model):
    category_name = models.CharField(max_length=255)
    category_code = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    created_on = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=50, default='active')

    def __str__(self):
        return self.category_name

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.category_name)
            slug = base_slug
            counter = 1
            while Category_db.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

class Service_db(models.Model):
    SERVICE_NAME_CHOICES = [
        ('cleaning', 'Cleaning'),
        ('repairing', 'Repairing'),
        ('polishing', 'Polishing'),
        ('restoration', 'Restoration'),
    ]
    service_name = models.CharField(max_length=50, choices=SERVICE_NAME_CHOICES)
    service_description = models.TextField()
    category = models.ForeignKey(
        'Category_db',
        on_delete=models.CASCADE,
        related_name='services'
    )
    service_price = models.DecimalField(max_digits=10, decimal_places=2)
    estimated_time = models.CharField(max_length=50)
    status = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_service_name_display()} - {self.category.category_name}"


class Store_db(models.Model):
    service_centre = models.ForeignKey(ServiceCentre_db, on_delete=models.SET_NULL, null=True)
    store_code = models.CharField(max_length=150)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    owner_full_name = models.CharField(max_length=150)
    owner_phone = models.CharField(max_length=15)
    owner_email = models.EmailField(unique=True)
    store_name = models.TextField(blank=True, null=True)
    location = models.CharField(max_length=150)
    pincode = models.CharField(max_length=10, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    commission_percentage = models.DecimalField(max_digits=5,decimal_places=2,default=0.00)
    account_name = models.CharField(max_length=150, blank=True, null=True)
    bank_branch = models.CharField(max_length=150, blank=True, null=True)
    account_number = models.CharField(max_length=50, blank=True, null=True)
    ifsc_code = models.CharField(max_length=20, blank=True, null=True)
    upi_id = models.CharField(max_length=100, blank=True, null=True)
    status = models.CharField(max_length=10, choices=[('active', 'Active'), ('inactive', 'Inactive')], default='active')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.store_name


class CollectionPoint_db(models.Model):
    COLLECTION_POINT_TYPE_CHOICES = [
        ('store', 'Store'),
        ('independent', 'Independent'),
    ]
    collection_point_code = models.CharField(max_length=150, unique=True)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    store = models.ForeignKey('Store_db',on_delete=models.SET_NULL,null=True, blank=True,related_name='collection_points')
    service_centre = models.ForeignKey('ServiceCentre_db',on_delete=models.SET_NULL,null=True, blank=True,related_name='collection_points')
    point_type = models.CharField(max_length=20, choices=COLLECTION_POINT_TYPE_CHOICES, default='store')
    operator_full_name = models.CharField(max_length=150)
    operator_phone = models.CharField(max_length=15)
    operator_email = models.EmailField(unique=True)
    collection_point_name = models.CharField(max_length=150)
    location = models.CharField(max_length=150)
    pincode = models.CharField(max_length=10, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=10, choices=[('active', 'Active'), ('inactive', 'Inactive')], default='active')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    qr_code = models.ImageField(upload_to='collection_point_qr/', blank=True, null=True)

    def __str__(self):
        return f"{self.collection_point_name} ({self.get_point_type_display()})"


class Customer_db(models.Model):
    store = models.ForeignKey(Store_db, on_delete=models.CASCADE, related_name='customers')
    customer_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.customer_name} ({self.phone})"


# ─────────────────────────────────────────────
# SCANNER
# Defined BEFORE ServiceOrder_db so the FK below resolves cleanly.
# ─────────────────────────────────────────────
class Scanner_db(models.Model):
    STATUS_CHOICES = [
        ('available', 'Available'),
        ('in_use',    'In Use'),
        ('completed', 'Completed'),
    ]

    scanner_label = models.CharField(max_length=50, unique=True)
    scanner_code  = models.CharField(max_length=50, unique=True, blank=True)
    status        = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available')
    qr_code       = models.ImageField(upload_to='scanner_qr/', blank=True, null=True)

    # Points to the CURRENT active order.
    # SET_NULL when scanner.reset() is called — the order row is NEVER deleted.
    current_order = models.ForeignKey('ServiceOrder_db',on_delete=models.SET_NULL,null=True, blank=True,related_name='scanner_current')   # renamed to avoid clash with ServiceOrder_db.scanner field
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.scanner_code:
            self.scanner_code = self.scanner_label
        super().save(*args, **kwargs)

    def reset(self):
        """
        Free this physical tag after service is done.
        Sets current_order=None and status='available'.
        Nothing in ServiceOrder_db is touched — all data lives forever there.
        """
        self.current_order = None
        self.status = 'available'
        self.save()

    def __str__(self):
        return self.scanner_label

class DiscountCoupon_db(models.Model):

    DISCOUNT_TYPE_CHOICES = [
        ('percentage', 'Percentage'),
        ('flat', 'Flat'),
    ]
    CUSTOMER_TYPE_CHOICES = [
        ('all', 'All Customers'),
        ('new', 'New Customers'),
        ('existing', 'Existing Customers'),
    ]
    ORDER_TYPE_CHOICES = [
        ('all', 'All Orders'),
        ('store', 'Pickup Orders'),
        ('home', 'Delivery Orders'),
    ]
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
    ]
    code = models.CharField(max_length=50, unique=True)
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True, null=True)
    discount_type = models.CharField(max_length=20,
        choices=DISCOUNT_TYPE_CHOICES
    )
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )
    max_discount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True
    )
    min_order_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0.00
    )
    customer_type = models.CharField(
        max_length=20,
        choices=CUSTOMER_TYPE_CHOICES,
        default='all'
    )
    total_usage_limit = models.PositiveIntegerField(
        blank=True,
        null=True
    )
    per_customer_limit = models.PositiveIntegerField(default=1)
    start_date = models.DateField()
    expiry_date = models.DateField()
    specific_services = models.ManyToManyField(
        'Service_db',
        blank=True,
        related_name='discount_coupons'
    )
    specific_customers = models.ManyToManyField(
        'Customer_db',
        blank=True,
        related_name='discount_coupons'
    )
    order_type = models.CharField(
        max_length=20,
        choices=ORDER_TYPE_CHOICES,
        default='all'
    )
    allow_stacking = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='active'
    )
    is_visible = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)
    def __str__(self):
        return f"{self.code} - {self.title}"


class CouponUsage_db(models.Model):
    coupon = models.ForeignKey(DiscountCoupon_db,on_delete=models.PROTECT, related_name='usages' )
    customer = models.ForeignKey('Customer_db',on_delete=models.PROTECT,related_name='coupon_usages')
    order = models.ForeignKey('ServiceOrder_db',on_delete=models.PROTECT,related_name='coupon_usages')
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2)
    used_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-used_at']
        constraints = [
            models.UniqueConstraint(
                fields=['order'],
                name='unique_coupon_order'
            )
        ]
    def __str__(self):
        return f"{self.coupon.code} - {self.order.order_id}"
    

class ServiceOrder_db(models.Model):

    DELIVERY_TYPE_CHOICES = [('store', 'Store Pickup'), ('home', 'Home Delivery')]
    PAYMENT_STATUS_CHOICES = [('Pending', 'Pending'), ('Paid', 'Paid'), ('Advance', 'Advance'), ('Failed', 'Failed'), ('Refunded', 'Refunded')]
    PAYMENT_METHOD_CHOICES = [('online', 'Online / UPI'), ('cash_on_hand', 'Cash on Hand'), ('cash_on_delivery', 'Cash on Delivery')]
    STATUS_CHOICES = [('Pending', 'Pending'), ('verified', 'Verified'), ('Processing', 'Processing'), ('Shipped', 'Shipped'), ('Delivered', 'Delivered'), ('Cancelled', 'Cancelled')]
    ORDER_TYPE_CHOICES = [('store', 'Store'), ('collection_point', 'Collection Point')]
    order_id = models.CharField(max_length=50, unique=True, blank=True)
    store = models.ForeignKey(Store_db, on_delete=models.CASCADE, related_name='orders')
    customer = models.ForeignKey(Customer_db, on_delete=models.CASCADE, related_name='orders')
    product_type = models.CharField(max_length=150)
    product_brand = models.CharField(max_length=150, blank=True, null=True)
    product_model = models.CharField(max_length=150, blank=True, null=True)
    product_color = models.CharField(max_length=100, blank=True, null=True)
    product_condition = models.TextField(blank=True, null=True)
    service = models.ForeignKey(Service_db, on_delete=models.SET_NULL, null=True, related_name='orders')
    special_instructions = models.TextField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    advance_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    paid_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    pickup_date = models.DateField(blank=True, null=True)
    delivery_date = models.DateField(blank=True, null=True)
    order_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Pending')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='cash_on_hand')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='Pending')
    order_type = models.CharField(max_length=20, choices=ORDER_TYPE_CHOICES, default='store')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    delivery_type = models.CharField(max_length=10, choices=DELIVERY_TYPE_CHOICES, default='store')
    delivery_city = models.CharField(max_length=150, blank=True, null=True)
    delivery_pincode = models.CharField(max_length=10, blank=True, null=True)
    delivery_address = models.TextField(blank=True, null=True)
    delivery_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    gateway_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    gateway_gst = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    scanner_label_used = models.CharField(max_length=100, blank=True, null=True)
    scanner_code_used = models.CharField(max_length=100, blank=True, null=True)
    scanner = models.ForeignKey(Scanner_db, on_delete=models.SET_NULL, null=True, blank=True, related_name='orders')
    collection_point = models.ForeignKey('CollectionPoint_db', on_delete=models.SET_NULL, null=True, blank=True, related_name='orders')
    commission_percentage_snapshot = models.DecimalField(max_digits=5, decimal_places=2, default=0.00)
    commission_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    cancellation_reason = models.TextField(blank=True, null=True)
    # coupon
    coupon = models.ForeignKey('DiscountCoupon_db',on_delete=models.SET_NULL,null=True,blank=True,related_name='orders')
    subtotal_amount = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    discount_amount = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    tracking_id = models.CharField(max_length=150, blank=True, null=True)
    tracking_url = models.URLField(max_length=500, blank=True, null=True)
    ready_delivery_method = models.CharField(
        max_length=30,
        choices=READY_DELIVERY_METHOD_CHOICES,
        blank=True,
        null=True
    )

    @property
    def grand_total(self):
        return self.total_amount

    @property
    def amount_paid(self):
        return self.paid_amount

    @property
    def balance_due(self):
        return max(self.grand_total - self.paid_amount, 0)

    def save(self, *args, **kwargs):

        if not self.order_id:
            last = ServiceOrder_db.objects.order_by('-id').first()
            num = (last.id + 1) if last else 1
            self.order_id = f"ORD{str(num).zfill(5)}"

        # Automatically update payment status
        if self.paid_amount >= self.total_amount and self.total_amount > 0:
            self.payment_status = 'Paid'
        elif self.paid_amount > 0:
            self.payment_status = 'Advance'
        else:
            self.payment_status = 'Pending'

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order_id} - {self.customer.customer_name}"


class ServiceOrderItem_db(models.Model):
    order    = models.ForeignKey('ServiceOrder_db', on_delete=models.CASCADE, related_name='items')
    service  = models.ForeignKey('Service_db', on_delete=models.SET_NULL, null=True, related_name='order_items')
    price    = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)
    notes    = models.TextField(blank=True, null=True)

    @property
    def total_price(self):
        return self.price * self.quantity

    def __str__(self):
        return f"{self.order.order_id} – {self.service}"


class ServiceOrderMedia_db(models.Model):
    MEDIA_TYPE_CHOICES = [
        ('photo', 'Photo'),
        ('video', 'Video'),
    ]
    order       = models.ForeignKey('ServiceOrder_db', on_delete=models.CASCADE, related_name='media')
    file        = models.FileField(upload_to='order_media/%Y/%m/')
    media_type  = models.CharField(max_length=10, choices=MEDIA_TYPE_CHOICES)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_media_type_display()} – {self.order.order_id}"

    @property
    def is_photo(self):
        return self.media_type == 'photo'

    @property
    def is_video(self):
        return self.media_type == 'video'


class OrderStatusLog_db(models.Model):
    order          = models.ForeignKey(ServiceOrder_db, on_delete=models.CASCADE, related_name='status_logs')
    order_status   = models.CharField(max_length=20)
    payment_status = models.CharField(max_length=20)
    note           = models.TextField(blank=True, null=True)
    updated_by     = models.CharField(max_length=150, default='Service Centre')
    created_at     = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} → {self.order_status} @ {self.created_at:%d %b %Y %H:%M}"


class CallLog_db(models.Model):
    CALL_STATUS_CHOICES = [
        ('Calling',      'Calling'),
        ('Connected',    'Connected'),
        ('Not Answered', 'Not Answered'),
        ('Busy',         'Busy'),
    ]
    order       = models.ForeignKey(ServiceOrder_db, on_delete=models.CASCADE, related_name='call_logs')
    call_status = models.CharField(max_length=20, choices=CALL_STATUS_CHOICES)
    called_by   = models.CharField(max_length=150, default='Service Centre')
    called_at   = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} – {self.call_status} @ {self.called_at:%d %b %H:%M}"


class PaymentTransaction_db(models.Model):
    PAYMENT_TYPE_CHOICES = [
        ('full',    'Full'),
        ('advance', 'Advance'),
    ]
    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('upi',  'Upi'),
    ]

    order             = models.ForeignKey(ServiceOrder_db, on_delete=models.CASCADE, related_name='transactions')
    transaction_no    = models.PositiveIntegerField(default=1)          # 1, 2, 3 …
    payment_type      = models.CharField(max_length=10, choices=PAYMENT_TYPE_CHOICES)
    payment_method    = models.CharField(max_length=10, choices=METHOD_CHOICES, default='cash')
    amount            = models.DecimalField(max_digits=10, decimal_places=2)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, null=True)
    razorpay_order_id   = models.CharField(max_length=100, blank=True, null=True)
    paid_by           = models.CharField(max_length=150, blank=True, null=True)  # store name / staff
    created_at        = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} – Txn #{self.transaction_no}"




class SCStatusVideo_db(models.Model):
    order = models.ForeignKey(
        'ServiceOrder_db',
        on_delete=models.CASCADE,
        related_name='status_videos'
    )
    status = models.CharField(max_length=50)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    note = models.TextField(blank=True, null=True)
    video = models.FileField(upload_to='sc_status_videos/%Y/%m/',blank=True,null=True)
    delivery_method = models.CharField(
        max_length=30,
        choices=READY_DELIVERY_METHOD_CHOICES,
        blank=True,
        null=True
    )
    uploaded_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} - {self.status}"    

class ServiceOrderReview_db(models.Model):

    REVIEW_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('active',  'Active'),
        ('hidden',  'Hidden'),
    ]

    order = models.ForeignKey(
        ServiceOrder_db,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    order_item = models.ForeignKey(
        ServiceOrderItem_db,
        on_delete=models.CASCADE,
        related_name='reviews',
        null=True, blank=True
    )
    customer = models.ForeignKey(
        Customer_db,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    rating      = models.PositiveSmallIntegerField()          # 1–5
    review_text = models.TextField(blank=True, null=True)

    status      = models.CharField(
        max_length=10,
        choices=REVIEW_STATUS_CHOICES,
        default='pending'
    )
    is_verified = models.BooleanField(default=False)         # True = verified purchase

    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('order', 'order_item', 'customer')

    def __str__(self):
        return f"{self.order.order_id} – {self.rating}★ [{self.status}]"

class SupportMessage_db(models.Model):
    STATUS_CHOICES = [
        ('new',         'New'),
        ('in_progress', 'In Progress'),
        ('resolved',    'Resolved'),
    ]

    name       = models.CharField(max_length=150)
    phone      = models.CharField(max_length=15)
    email      = models.EmailField()
    message    = models.TextField()
    status     = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.phone}) — {self.status}"

    class Meta:
        ordering = ['-created_at']

class ContactEnquiry_db(models.Model):
    STATUS_CHOICES = [
        ('new',         'New'),
        ('in_progress', 'In Progress'),
        ('resolved',    'Resolved'),
    ]

    name       = models.CharField(max_length=150)
    phone      = models.CharField(max_length=15)
    email      = models.EmailField()
    subject    = models.CharField(max_length=255)
    message    = models.TextField()
    status     = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} — {self.subject} [{self.status}]"

    class Meta:
        ordering = ['-created_at']


class SCStatusUpdate_db(models.Model):
 
    SC_STATUS_CHOICES = [
        ('order_received',       'Order Received'),
        ('pickup_scheduled',     'Pickup Scheduled'),
        ('item_collected',      'Item Collected'),
        ('inspection',           'Inspection'),
        ('work_in_progress',     'Work In Progress'),
        ('finishing_polishing',  'Finishing / Polishing'),
        ('quality_check',        'Quality Check'),
        ('completed',            'Completed'), 
        ('ready_for_delivery',   'Ready for Delivery'),
        ('delivered',            'Delivered'),
        ('other',                'Other'),
    ]
    order      = models.ForeignKey(
        'ServiceOrder_db',
        on_delete=models.CASCADE,
        related_name='sc_status_updates'
    )
    status     = models.CharField(max_length=50, choices=SC_STATUS_CHOICES)
    note       = models.TextField(blank=True, null=True)
    updated_by = models.CharField(max_length=150, default='Service Centre')
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ['-created_at']
 
    def __str__(self):
        return f"{self.order.order_id} → {self.get_status_display()} @ {self.created_at:%d %b %Y %H:%M}"
 
    @property
    def display_label(self):
        """Returns note content if status is 'other', else the status display name."""
        if self.status == 'other' and self.note:
            return self.note
        return self.get_status_display()
 
class OrderRefund_db(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('cash',          'Cash'),
        ('upi',           'UPI'),
        ('card',          'Card'),
        ('bank_transfer', 'Bank Transfer'),
    ]

    order          = models.ForeignKey(ServiceOrder_db, on_delete=models.CASCADE, related_name='refunds')
    amount         = models.DecimalField(max_digits=10, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES)
    refunded_by    = models.CharField(max_length=150)   # admin name
    refunded_to    = models.CharField(max_length=150)   # customer name
    note           = models.TextField(blank=True, null=True)
    created_at     = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} — Refund ₹{self.amount}"

    class Meta:
        ordering = ['-created_at']




class ActivityLog_db(models.Model):
    ACTION_CHOICES = [
        ('CREATE', 'Create'),
        ('UPDATE', 'Update'),
        ('DELETE', 'Delete'),
        ('LOGIN', 'Login'),
        ('LOGOUT', 'Logout'),
        ('PAYMENT', 'Payment'),
        ('OTHER', 'Other'),
    ]
    SOURCE_CHOICES = [
        ('Admin', 'Admin'),
        ('Store', 'Store'),
        ('SC', 'Service Centre'),
        ('CP', 'Collection Point'),
    ]

    source = models.CharField(
    max_length=20,
    choices=SOURCE_CHOICES,
    default='Unknown'
)

    actor_name = models.CharField(max_length=150, default='System')
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    module = models.CharField(max_length=100)
    comment = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.actor_name} - {self.action} - {self.module}"     


class MonthlyPayout_db(models.Model):

    PAYMENT_METHOD_CHOICES = [
        ('bank_transfer', 'Bank Transfer'),
        ('upi', 'UPI'),
        ('cash', 'Cash'),
        ('cheque', 'Cheque'),
        ('other', 'Other'),
    ]

    store = models.ForeignKey(Store_db, on_delete=models.PROTECT, related_name='monthly_payouts', null=True, blank=True)
    year = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES)
    transaction_id = models.CharField(max_length=150, blank=True, null=True)
    attachment = models.FileField(upload_to='payout_attachments/', blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='Released', choices=[('Released', 'Released')])
    released_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('store', 'year', 'month')

    def __str__(self):
        return f"{self.store.store_name if self.store else 'Legacy Global Payout'} - {self.year}-{self.month:02d} - {self.status}"

class ProductCategory_db(models.Model):
    category_name = models.CharField(max_length=255)
    category_code = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20,
        choices=[
            ('active', 'Active'),
            ('inactive', 'Inactive'),],
        default='active')
    created_by = models.CharField(max_length=20,
            choices=[
                ('admin', 'Admin'),
                ('service_centre', 'Service Centre'),
            ],
    default='admin')
    service_centre = models.ForeignKey(ServiceCentre_db, on_delete=models.CASCADE, null=True, blank=True, related_name='product_categories')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return self.category_name

class Product_db(models.Model):
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    image = models.ImageField(upload_to='products/',blank=True,null=True)
    color = models.CharField(max_length=100,blank=True,null=True)
    size = models.CharField(max_length=100,blank=True,null=True)
    stock = models.PositiveIntegerField(default=0)
    price = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    category = models.ForeignKey(ProductCategory_db,on_delete=models.PROTECT,related_name='products')
    created_by = models.CharField(max_length=20,
        choices=[
            ('admin', 'Admin'),
            ('service_centre', 'Service Centre'),
        ],
        default='admin')
    service_centre = models.ForeignKey(ServiceCentre_db, on_delete=models.CASCADE, null=True, blank=True, related_name='products')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class ExtraCharge_db(models.Model):

    PAYMENT_STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Paid', 'Paid'),
    ]
    order = models.ForeignKey( ServiceOrder_db,on_delete=models.CASCADE, related_name='extra_charges')
    amount = models.DecimalField( max_digits=10,decimal_places=2)
    reason = models.TextField()
    product = models.ForeignKey(Product_db,on_delete=models.SET_NULL,null=True,blank=True,related_name='order_extra_charges')
    is_sent_to_customer = models.BooleanField(default=True)
    product_name = models.CharField(max_length=255, blank=True, null=True)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10,decimal_places=2,null=True,blank=True)
    payment_status = models.CharField(max_length=20,choices=PAYMENT_STATUS_CHOICES,default='Pending')
    razorpay_payment_id = models.CharField(max_length=100,blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return f"{self.order.order_id} - ₹{self.amount}"        


class GSTSettings(models.Model):
    gst_enabled = models.BooleanField(default=False)
    gstin = models.CharField(max_length=15, blank=True)
    business_state = models.CharField(max_length=100,default="Kerala")
    business_state_code = models.CharField(max_length=2,default="32")
    default_gst_rate = models.PositiveSmallIntegerField(default=18)
    price_includes_gst = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "GST Settings"

    class Meta:
        verbose_name = "GST Settings"    


