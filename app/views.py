from django.shortcuts import render, redirect
from django.contrib import messages
from django.http import JsonResponse, Http404
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q, Sum
from decimal import Decimal
import json, hmac, hashlib
from django.contrib.auth import authenticate, login, logout
from app.utils import log_activity
from app.models import *
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.db.models import Sum


try:
    import razorpay
    from django.conf import settings
    RAZORPAY_AVAILABLE = True
except ImportError:
    RAZORPAY_AVAILABLE = False


   
def admin_login(request):
    saved_message = None

    if request.method == 'POST':
        u = request.POST.get('username', '').strip()
        p = request.POST.get('password', '').strip()

        user = authenticate(request, username=u, password=p)

        if user is not None and user.is_superuser:
            login(request, user)
            return redirect('admin_home')
        else:
            saved_message = True

    return render(request, 'admin/admin_login.html', {'saved_message': saved_message})



def admin_logout(request):
    logout(request)
    return redirect('admin_login')


def qr_redirect(request):
    barcode = request.GET.get('barcode', '').strip()

    if not barcode:
        raise Http404("No barcode provided.")

    scanner = (
        Scanner_db.objects
        .select_related('current_order')
        .filter(
            Q(scanner_label=barcode) |
            Q(scanner_code=barcode)
        )
        .first()
    )

    if scanner:
        if scanner.current_order:
            return redirect('index')

        return redirect(
            'qr_customer_order',
            scanner_label=scanner.scanner_label
        )

    cp = CollectionPoint_db.objects.filter(
        collection_point_code=barcode,
        is_active=True
    ).first()

    if cp:
        return redirect(
            'cp_qr_landing',
            cp_code=cp.collection_point_code
        )

    raise Http404(
        f"No handler for barcode '{barcode}'."
    )


def qr_customer_order(request, scanner_label):
    # =========================================================
    # FIND SCANNER
    # =========================================================
    scanner = (
        Scanner_db.objects
        .filter(scanner_label=scanner_label)
        .first()
    )

    if not scanner:
        scanner = (
            Scanner_db.objects
            .filter(scanner_code=scanner_label)
            .first()
        )

    if not scanner:
        raise Http404("Scanner not found.")

    # Scanner already linked to an active order
    if scanner.current_order:
         return redirect('index')

    # =========================================================
    # FORM DATA
    # =========================================================
    services = (
        Service_db.objects
        .filter(status=True)
        .select_related('category')
        .order_by(
            'category__category_name',
            'service_name'
        )
    )

    categories = (
        Category_db.objects
        .filter(status='active')
        .order_by('category_name')
    )

    service_centres = (
        ServiceCentre_db.objects
        .filter(
            status='active',
            is_active=True
        )
        .order_by('service_centre_name')
    )

    # =========================================================
    # POST
    # =========================================================
    if request.method == 'POST':

        # -----------------------------------------------------
        # CUSTOMER
        # -----------------------------------------------------
        customer_name = request.POST.get(
            'customer_name',
            ''
        ).strip()

        phone = request.POST.get(
            'phone',
            ''
        ).strip()

        email = (
            request.POST.get(
                'email',
                ''
            ).strip()
            or None
        )

        address = (
            request.POST.get(
                'address',
                ''
            ).strip()
            or None
        )

        # -----------------------------------------------------
        # SERVICE CENTRE
        # -----------------------------------------------------
        service_centre_id = request.POST.get(
            'service_centre',
            ''
        ).strip()

        # -----------------------------------------------------
        # PRODUCT
        # -----------------------------------------------------
        product_type = request.POST.get(
            'product_type',
            ''
        ).strip()

        product_brand = (
            request.POST.get(
                'product_brand',
                ''
            ).strip()
            or None
        )

        product_model = (
            request.POST.get(
                'product_model',
                ''
            ).strip()
            or None
        )

        product_color = (
            request.POST.get(
                'product_color',
                ''
            ).strip()
            or None
        )

        product_condition = (
            request.POST.get(
                'product_condition',
                ''
            ).strip()
            or None
        )

        # -----------------------------------------------------
        # SERVICES
        # -----------------------------------------------------
        service_ids = request.POST.getlist(
            'service_id'
        )

        special_instructions = (
            request.POST.get(
                'special_instructions',
                ''
            ).strip()
            or None
        )

        # -----------------------------------------------------
        # DELIVERY
        # -----------------------------------------------------
        delivery_type = request.POST.get(
            'delivery_type',
            'store'
        ).strip()

        delivery_city = (
            request.POST.get(
                'delivery_city',
                ''
            ).strip()
            or None
        )

        delivery_pincode = (
            request.POST.get(
                'delivery_pincode',
                ''
            ).strip()
            or None
        )

        delivery_address = (
            request.POST.get(
                'delivery_address',
                ''
            ).strip()
            or None
        )

        # -----------------------------------------------------
        # DELIVERY CHARGE
        # -----------------------------------------------------
        try:
            delivery_charge = Decimal(
                request.POST.get(
                    'delivery_charge',
                    '0'
                ) or '0'
            ).quantize(
                Decimal('0.01')
            )
        except (
            InvalidOperation,
            ValueError,
            TypeError
        ):
            delivery_charge = Decimal('0.00')

        # -----------------------------------------------------
        # PAYMENT METHOD
        # -----------------------------------------------------
        payment_method = (
            request.POST.get(
                'payment_method',
                ''
            ).strip()
            or request.POST.get(
                'hid_payment_method',
                ''
            ).strip()
            or 'online'
        )

        # Backward compatibility
        payment_method = {
            'upi': 'online',
            'cash': 'cash_on_hand',
        }.get(
            payment_method,
            payment_method
        )

        allowed_payment_methods = [
            'online',
            'cash_on_hand',
            'cash_on_delivery',
        ]

        if payment_method not in allowed_payment_methods:
            payment_method = 'online'

        # -----------------------------------------------------
        # ONLINE PAYMENT DATA
        # -----------------------------------------------------
        payment_done = (
            request.POST.get(
                'hid_payment_done',
                '0'
            ) == '1'
        )

        payment_type = request.POST.get(
            'hid_payment_type',
            'full'
        ).strip()

        advance_amount_raw = request.POST.get(
            'hid_advance_amount',
            '0'
        ).strip()

        razorpay_payment_id = request.POST.get(
            'razorpay_payment_id',
            ''
        ).strip()

        razorpay_order_id = request.POST.get(
            'razorpay_order_id',
            ''
        ).strip()

        razorpay_signature = request.POST.get(
            'razorpay_signature',
            ''
        ).strip()

        form_data = request.POST

        # =====================================================
        # VALIDATION
        # =====================================================
        errors = []

        if not customer_name:
            errors.append(
                'Customer name is required.'
            )

        if not phone.isdigit() or len(phone) != 10:
            errors.append(
                'Enter a valid 10 digit phone number.'
            )

        if not service_centre_id:
            errors.append(
                'Please select a service centre.'
            )

        if not product_type:
            errors.append(
                'Please select a product type.'
            )

        if not service_ids:
            errors.append(
                'Please select at least one service.'
            )

        if delivery_type == 'home':

            if not delivery_city:
                errors.append(
                    'City is required for home delivery.'
                )

            if not delivery_address:
                errors.append(
                    'Delivery address is required.'
                )

            if not delivery_pincode:
                errors.append(
                    'Pincode is required.'
                )

        # Online payment is required ONLY for online
        if (
            payment_method == 'online'
            and not payment_done
        ):
            errors.append(
                'Please complete the online payment before placing the order.'
            )

        # =====================================================
        # ERROR CONTEXT
        # =====================================================
        context = {
            'scanner': scanner,
            'services': services,
            'categories': categories,
            'service_centres': service_centres,
            'form_data': form_data,
            'selected_service_ids': [
                int(x)
                for x in service_ids
                if x.isdigit()
            ],
            'razorpay_key': settings.RAZORPAY_KEY_ID,
        }

        if errors:

            for error in errors:
                messages.error(
                    request,
                    error
                )

            return render(
                request,
                'qr_customer_order.html',
                context
            )

        # =====================================================
        # SERVICE CENTRE
        # =====================================================
        try:

            service_centre = (
                ServiceCentre_db.objects
                .get(
                    id=service_centre_id,
                    status='active',
                    is_active=True
                )
            )

        except ServiceCentre_db.DoesNotExist:

            messages.error(
                request,
                'Invalid service centre.'
            )

            return render(
                request,
                'qr_customer_order.html',
                context
            )

        # =====================================================
        # SERVICES
        # =====================================================
        selected_services = (
            Service_db.objects
            .filter(
                id__in=service_ids,
                status=True
            )
            .select_related('category')
        )

        if not selected_services.exists():

            messages.error(
                request,
                'Invalid service selection.'
            )

            return render(
                request,
                'qr_customer_order.html',
                context
            )

        # =====================================================
        # STORE
        #
        # Selected Service Centre -> Active Store
        # Collection / QR Order will first belong to Store.
        # =====================================================
        store = (
            Store_db.objects
            .filter(
                service_centre=service_centre,
                is_active=True,
                status='active'
            )
            .first()
        )

        if not store:

            messages.error(
                request,
                'No active store is available for the selected service centre.'
            )

            return render(
                request,
                'qr_customer_order.html',
                context
            )

        # =====================================================
        # CUSTOMER
        # =====================================================
        customer = (
            Customer_db.objects
            .filter(
                phone=phone,
                store=store
            )
            .first()
        )

        if customer:

            customer.customer_name = customer_name

            if email:
                customer.email = email

            if address:
                customer.address = address

            customer.save()

        else:

            customer = Customer_db.objects.create(
                store=store,
                customer_name=customer_name,
                phone=phone,
                email=email,
                address=address
            )

        # =====================================================
        # TOTAL CALCULATION
        # =====================================================
        services_subtotal = sum(
            (
                Decimal(
                    str(service.service_price)
                )
                for service in selected_services
            ),
            Decimal('0.00')
        )

        base_total = (
            services_subtotal
            + delivery_charge
        ).quantize(
            Decimal('0.01')
        )

        # =====================================================
        # RAZORPAY FEE
        #
        # ONLY ONLINE PAYMENT
        # =====================================================
        if payment_method == 'online':

            razorpay_fee = (
                base_total
                * Decimal(
                    str(
                        getattr(
                            settings,
                            'RAZORPAY_FEE_RATE',
                            Decimal('0.02')
                        )
                    )
                )
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            razorpay_gst = (
                razorpay_fee
                * Decimal(
                    str(
                        getattr(
                            settings,
                            'RAZORPAY_GST_RATE',
                            Decimal('0.18')
                        )
                    )
                )
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            grand_total = (
                base_total
                + razorpay_fee
                + razorpay_gst
            ).quantize(
                Decimal('0.01')
            )

        else:

            # No gateway fee for cash
            razorpay_fee = Decimal('0.00')
            razorpay_gst = Decimal('0.00')

            grand_total = base_total

        # =====================================================
        # PAID NOW
        # =====================================================
        if payment_method == 'online':

            try:

                paid_now = Decimal(
                    advance_amount_raw or '0'
                ).quantize(
                    Decimal('0.01'),
                    rounding=ROUND_HALF_UP
                )

            except (
                InvalidOperation,
                ValueError,
                TypeError
            ):

                paid_now = Decimal('0.00')

            paid_now = max(
                Decimal('0.00'),
                min(
                    paid_now,
                    grand_total
                )
            )

        else:

            # Cash is NOT paid at order creation
            paid_now = Decimal('0.00')

        # =====================================================
        # ONLINE ADVANCE VALIDATION
        # =====================================================
        if (
            payment_method == 'online'
            and payment_type == 'advance'
        ):

            minimum_advance = (
                grand_total
                * Decimal('0.50')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            if paid_now < minimum_advance:

                messages.error(
                    request,
                    f'Advance payment must be at least '
                    f'₹{minimum_advance} '
                    f'(50% of ₹{grand_total}).'
                )

                return render(
                    request,
                    'qr_customer_order.html',
                    context
                )

        # Full online payment
        if (
            payment_method == 'online'
            and payment_type == 'full'
        ):

            if paid_now != grand_total:

                messages.error(
                    request,
                    'Full payment amount does not match the order total.'
                )

                return render(
                    request,
                    'qr_customer_order.html',
                    context
                )

        # =====================================================
        # VERIFY RAZORPAY
        #
        # ONLY ONLINE
        # =====================================================
        if payment_method == 'online':

            if not verify_razorpay_sig(
                razorpay_order_id,
                razorpay_payment_id,
                razorpay_signature
            ):

                messages.error(
                    request,
                    'Payment verification failed. Please try again.'
                )

                return render(
                    request,
                    'qr_customer_order.html',
                    context
                )

        # =====================================================
        # PAYMENT STATUS
        # =====================================================
        if payment_method == 'online':

            if paid_now >= grand_total:
                payment_status = 'Paid'

            elif paid_now > Decimal('0.00'):
                payment_status = 'Advance'

            else:
                payment_status = 'Pending'

        else:

            # Cash/COD is pending until actual collection
            payment_status = 'Pending'

        # =====================================================
        # CREATE ORDER
        # =====================================================
        order = ServiceOrder_db.objects.create(

            store=store,

            customer=customer,

            # QR customer order belongs to store
            order_type='store',

            # No collection point for direct scanner order
            collection_point=None,

            product_type=product_type,

            product_brand=product_brand,

            product_model=product_model,

            product_color=product_color,

            product_condition=product_condition,

            service=selected_services.first(),

            special_instructions=special_instructions,

            notes=(
                f'Services: ₹{services_subtotal} | '
                f'Delivery: ₹{delivery_charge} | '
                f'Gateway Fee: ₹{razorpay_fee} | '
                f'GST on Gateway Fee: ₹{razorpay_gst} | '
                f'Payment Method: {payment_method} | '
                f'Service Centre: '
                f'{service_centre.service_centre_name}'
            ),

            total_amount=grand_total,

            paid_amount=paid_now,
            advance_amount=paid_now,

            pickup_date=None,

            delivery_date=None,

            order_status='Pending',

            payment_status=payment_status,

            delivery_type=delivery_type,

            delivery_city=delivery_city,

            delivery_pincode=delivery_pincode,

            delivery_address=delivery_address,

            delivery_charge=delivery_charge,

            gateway_fee=razorpay_fee,

            gateway_gst=razorpay_gst,

            scanner_label_used=scanner.scanner_label,

            scanner_code_used=scanner.scanner_code,

            scanner=scanner,
        )

        # =====================================================
        # ORDER ITEMS
        # =====================================================
        for service in selected_services:

            ServiceOrderItem_db.objects.create(
                order=order,
                service=service,
                price=service.service_price,
                quantity=1
            )

        # =====================================================
        # SCANNER LINK
        # =====================================================
        scanner.current_order = order
        scanner.status = 'in_use'

        scanner.save(
            update_fields=[
                'current_order',
                'status',
                'updated_at'
            ]
        )

        # =====================================================
        # PAYMENT TRANSACTION
        #
        # ONLINE:
        #   Create UPI transaction.
        #
        # CASH:
        #   DO NOT create transaction now.
        #   Store creates transaction when cash is actually received.
        # =====================================================
        if payment_method == 'online':

            PaymentTransaction_db.objects.create(

                order=order,

                transaction_no=1,

                payment_type=(
                    'full'
                    if paid_now >= grand_total
                    else 'advance'
                ),

                payment_method='upi',

                amount=paid_now,

                razorpay_payment_id=(
                    razorpay_payment_id
                    or None
                ),

                razorpay_order_id=(
                    razorpay_order_id
                    or None
                ),

                paid_by=customer_name
            )

        # =====================================================
        # MEDIA
        # =====================================================
        for file in request.FILES.getlist('photos'):

            ServiceOrderMedia_db.objects.create(
                order=order,
                file=file,
                media_type='photo'
            )

        for file in request.FILES.getlist('videos'):

            ServiceOrderMedia_db.objects.create(
                order=order,
                file=file,
                media_type='video'
            )

        # =====================================================
        # STATUS LOG
        # =====================================================
        service_names = ', '.join(
            service.get_service_name_display()
            for service in selected_services
        )

        if payment_method == 'online':

            payment_note = (
                f'Payment: Online / UPI. '
                f'Paid: ₹{paid_now}.'
            )

        elif payment_method == 'cash_on_hand':

            payment_note = (
                f'Payment: Cash on Hand. '
                f'Pending: ₹{grand_total}. '
                f'Cash collection is pending at '
                f'Store: {store}. '
                f'Order flow: Store → Service Centre.'
            )

        else:

            payment_note = (
                f'Payment: Cash on Delivery. '
                f'Pending: ₹{grand_total}.'
            )

        OrderStatusLog_db.objects.create(

            order=order,

            order_status='Pending',

            payment_status=payment_status,

            note=(
                f'Order created through scanner QR. '
                f'Services: {service_names}. '
                f'{payment_note}'
            ),

            updated_by='Customer QR'
        )
        log_activity(
            actor_name=customer.customer_name,
            action="CREATE",
            module="Orders",
            source="Customer",
            comment=(
                f"Order {order.order_id} created through QR scanner. "
                f"Total: ₹{order.total_amount}. "
                f"Payment Status: {payment_status}. "
                f"Payment Method: {payment_method}."
            )
        )
        # =====================================================
        # SUCCESS MESSAGE
        # =====================================================
        if payment_method == 'online':

            messages.success(
                request,
                f'Order {order.order_id} created '
                f'& payment confirmed!'
            )

        elif payment_method == 'cash_on_hand':

            messages.success(
                request,
                f'Order {order.order_id} created successfully. '
                f'₹{grand_total} is pending. '
                f'Cash will be collected at the Store.'
            )

        else:

            messages.success(
                request,
                f'Order {order.order_id} created successfully. '
                f'₹{grand_total} is pending as Cash on Delivery.'
            )

        # =====================================================
        # SUCCESS PAGE
        # =====================================================
        authorize_order_session(request, order)

        return redirect(
            'order_detail',
            order_id=order.order_id
        )

    # =========================================================
    # GET
    # =========================================================
    return render(
        request,
        'qr_customer_order.html',
        {
            'scanner': scanner,
            'services': services,
            'categories': categories,
            'service_centres': service_centres,
            'form_data': {},
            'selected_service_ids': [],
            'razorpay_key': settings.RAZORPAY_KEY_ID,
        }
    )

# ── Helpers ───────────────────────────────────────────────────────────────────

def get_razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def verify_razorpay_sig(rz_order_id, rz_payment_id, rz_signature):
    try:
        msg      = f'{rz_order_id}|{rz_payment_id}'.encode()
        expected = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode(), msg, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, rz_signature)
    except Exception:
        return False


ORDER_STEPS = ['Pending', 'Processing', 'Ready', 'Delivered']


def build_steps(order):

    status = order.order_status
    steps = []

    latest_sc_status = (
        order.sc_status_updates
        .order_by('-created_at')
        .first()
    )

    # Completed → Customer Ready
    if latest_sc_status and latest_sc_status.status == 'completed':
        status = 'Ready'

    # Existing Ready for Delivery workflow
    elif status == 'Shipped':
        status = 'Ready'

    if status == 'Cancelled':
        for label in ORDER_STEPS:
            steps.append({
                'label': label,
                'state': 'cancelled'
            })
        return steps

    status_idx = (
        ORDER_STEPS.index(status)
        if status in ORDER_STEPS
        else 0
    )

    for idx, label in enumerate(ORDER_STEPS):

        if idx < status_idx:
            state = 'done'
        elif idx == status_idx:
            state = 'active'
        else:
            state = 'pending'

        steps.append({
            'label': label,
            'state': state
        })

    return steps

def authorize_order_session(request, order):
    authorized_orders = request.session.get(
        'authorized_order_ids',
        []
    )

    if order.order_id not in authorized_orders:
        authorized_orders.append(order.order_id)

    request.session['authorized_order_ids'] = authorized_orders[-20:]
    request.session.modified = True


# ── 1. INDEX / TRACK ORDER ────────────────────────────────────────────────────


def index(request):
    error = request.session.pop('track_order_error', None)
    order_id_val = request.session.pop('track_order_id', '')
    phone_val = request.session.pop('track_phone', '')

    # HOMEPAGE STATS
    stats = {
        'total_stores': Store_db.objects.filter(
            status='active',
            is_active=True
        ).count(),

        'total_service_centres': ServiceCentre_db.objects.filter(
            status='active',
            is_active=True
        ).count(),

        'total_orders': ServiceOrder_db.objects.count(),

        'total_customers': Customer_db.objects.count(),
    }

    # CUSTOMER REVIEWS
    reviews = ServiceOrderReview_db.objects.filter(
        status='active'
    ).select_related(
        'customer',
        'order'
    ).order_by('-created_at')[:3]

    # TRACK ORDER
    if request.method == 'POST':

        order_id_val = request.POST.get('order_id', '').strip()
        phone_val = request.POST.get('phone', '').strip()

        # Phone number is compulsory
        phone_digits = ''.join(
            char for char in phone_val if char.isdigit()
        )

        if not phone_digits:
            error = 'Please enter your Mobile Number.'

        elif len(phone_digits) < 10 or len(phone_digits) > 12:
            error = 'Please enter a valid Mobile Number.'

        else:
            # Support both 10-digit and +91 formats
            phone_number = phone_digits[-10:]

            phone_variations = [
                phone_number,
                '+91' + phone_number,
                '91' + phone_number,
            ]

            # CASE 1: Order ID + Phone Number
            if order_id_val:

                order = ServiceOrder_db.objects.filter(
                    order_id__iexact=order_id_val,
                    customer__phone__in=phone_variations
                ).first()

                if order:
                    authorize_order_session(request, order)

                    return redirect(
                        'order_detail',
                        order_id=order.order_id
                    )

                error = (
                    'Order ID and Mobile Number do not match. '
                    'Please check and try again.'
                )

            # CASE 2: Phone Number only
            else:

                orders = ServiceOrder_db.objects.filter(
                    customer__phone__in=phone_variations
                ).select_related(
                    'customer',
                    'store'
                ).order_by('-id')

                if orders.exists():

                    # Authorize matching orders for this session
                    for order in orders:
                        authorize_order_session(request, order)

                    # Store matching order IDs for the list page
                    request.session['tracked_order_ids'] = list(
                        orders.values_list('order_id', flat=True)
                    )

                    request.session.modified = True

                    return redirect('order_list')

                error = 'No orders found for this Mobile Number.'

    return render(
        request,
        'index.html',
        {
            'error': error,
            'order_id': order_id_val,
            'phone': phone_val,
            'stats': stats,
            'reviews': reviews,
        }
    )



def order_list(request):

    tracked_order_ids = request.session.get('tracked_order_ids', [])

    if not tracked_order_ids:
        return redirect('index')

    orders = ServiceOrder_db.objects.filter(
        order_id__in=tracked_order_ids
    ).select_related(
        'customer'
    ).order_by('-created_at')

    if not orders.exists():
        request.session.pop('tracked_order_ids', None)
        return redirect('index')

    return render(
        request,
        'order_list.html',
        {
            'orders': orders,
        }
    )



def order_detail(request, order_id):

    order = ServiceOrder_db.objects.filter(
        order_id=order_id
    ).select_related(
        'customer',
        'store',
        'collection_point',
        'service__category'
    ).first()

    if not order:
        messages.error(request, 'Order not found.')
        return redirect('index')

    # ==========================================
    # SECURITY CHECK
    # ==========================================

    authorized_orders = request.session.get(
        'authorized_order_ids',
        []
    )

    if order.order_id not in authorized_orders:
        messages.error(
            request,
            'Please verify your Order ID and Mobile Number first.'
        )
        return redirect('index')

    customer = order.customer

    # ==========================================
    # ORDER ITEMS
    # ==========================================

    items_qs = ServiceOrderItem_db.objects.filter(
        order=order
    ).select_related('service__category')

    items = []

    for item in items_qs:

        existing_review = ServiceOrderReview_db.objects.filter(
            order=order,
            order_item=item,
            customer=customer,
        ).first()

        items.append({
            'id': item.id,
            'service_name': (
                item.service.get_service_name_display()
                if item.service else '—'
            ),
            'category': (
                item.service.category.category_name
                if item.service and item.service.category
                else '—'
            ),
            'quantity': item.quantity,
            'price': item.price,
            'total': item.total_price,
            'notes': item.notes,
            'existing_review': existing_review,
        })

    # ==========================================
    # FALLBACK SINGLE SERVICE
    # ==========================================

    if not items and order.service:

        existing_review = ServiceOrderReview_db.objects.filter(
            order=order,
            order_item=None,
            customer=customer,
        ).first()

        items = [{
            'id': None,
            'service_name': order.service.get_service_name_display(),
            'category': (
                order.service.category.category_name
                if order.service.category else '—'
            ),
            'quantity': 1,
            'price': order.service.service_price,
            'total': order.service.service_price,
            'notes': order.special_instructions,
            'existing_review': existing_review,
        }]

    # ==========================================
    # ORDER SUMMARY
    # ==========================================

        # ==========================================
    # DISPLAY DELIVERY TYPE
    # ==========================================

    if order.ready_delivery_method == 'india_post_pickup':
        display_delivery_type = 'Home Delivery'

    elif order.ready_delivery_method == 'service_centre_pickup':
        display_delivery_type = 'Pickup Delivery'

    elif order.delivery_type == 'home':
        display_delivery_type = 'Home Delivery'

    else:
        display_delivery_type = 'Pickup Delivery'

    steps = build_steps(order)

    subtotal = sum(
        item['total'] for item in items
    )
    # COUPON DISCOUNT
    coupon_discount = Decimal(str(order.discount_amount or 0))
    applied_coupon = order.coupon
    # ==========================================
    # GST CALCULATION - SAME AS SC BILL
    # ==========================================

    gst_enabled = False
    gst_rate = Decimal('0.00')
    gst_amount = Decimal('0.00')
    half_gst_rate = Decimal('0.00')
    cgst_amount = Decimal('0.00')
    sgst_amount = Decimal('0.00')

    gst_settings = GSTSettings.objects.first()

    if gst_settings and gst_settings.gst_enabled:

        gst_enabled = True

        gst_rate = Decimal(str(gst_settings.default_gst_rate))

        # Service subtotal + delivery charge
        gst_base_amount = max(
            Decimal('0.00'),
            subtotal
            + (order.delivery_charge or Decimal('0.00'))
            - coupon_discount
        )

        if gst_settings.price_includes_gst:

            gst_amount = (
                gst_base_amount * gst_rate /
                (Decimal('100') + gst_rate)
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

        else:

            gst_amount = (
                gst_base_amount * gst_rate / Decimal('100')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

        half_gst_rate = gst_rate / Decimal('2')

        cgst_amount = (
            gst_amount / Decimal('2')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )

        sgst_amount = gst_amount - cgst_amount

    # ==========================================
    # PAYMENT HISTORY
    # ==========================================

    transactions = PaymentTransaction_db.objects.filter(
        order=order
    ).order_by('created_at')

    # ==========================================
    # SERVICE CENTRE EXTRA CHARGES
    # ==========================================

    extra_charges = ExtraCharge_db.objects.filter(
        order=order,
        product__isnull=True
    ).order_by('-created_at')

    extra_charge_logs = order.status_logs.filter(
        note__startswith='SC_EXTRA_CHARGE:'
    ).order_by('-created_at')

    # ==========================================
    # PRODUCT EXTRA CHARGES
    # ==========================================

    product_extra_charges = ExtraCharge_db.objects.filter(
        order=order,
        product__isnull=False,
        is_sent_to_customer=True
    ).select_related(
        'product'
    ).order_by('-created_at')

    product_extra_total = (
        product_extra_charges.aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0.00')
    )

    pending_product_charges = product_extra_charges.filter(
        payment_status='Pending'
    )

    pending_product_total = (
        pending_product_charges.aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0.00')
    )

    # ==========================================
    # PENDING NORMAL EXTRA CHARGES
    # ==========================================

    pending_normal_charges = ExtraCharge_db.objects.filter(
        order=order,
        product__isnull=True,
        is_sent_to_customer=True,
        payment_status='Pending'
    )

    normal_extra_total = (
        pending_normal_charges.aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0.00')
    )

    # COMBINED PAYMENT CALCULATION
    balance = order.balance_due or Decimal('0.00')
    total_extra_pending = Decimal('0.00')
    total_payable = balance
    # ==========================================
    # COMBINED RAZORPAY ORDER

    razorpay_order_id = ''
    razorpay_key_id = ''
    razorpay_amount = 0

    if total_payable > 0 and RAZORPAY_AVAILABLE:

        try:

            client = get_razorpay_client()

            normal_charge_ids = ','.join(
                str(charge.pk)
                for charge in pending_normal_charges
            )

            product_charge_ids = ','.join(
                str(charge.pk)
                for charge in pending_product_charges
            )

            rz_order = client.order.create({
                'amount': int(total_payable * 100),
                'currency': 'INR',
                'receipt': order.order_id,
                'payment_capture': 1,
                'notes': {
                    'payment_for': 'combined_order_payment',
                    'order_id': order.order_id,
                    'base_balance': str(balance),
                    'normal_charge_ids': normal_charge_ids,
                    'product_charge_ids': product_charge_ids,
                }
            })

            razorpay_order_id = rz_order['id']
            razorpay_key_id = settings.RAZORPAY_KEY_ID
            razorpay_amount = int(total_payable * 100)

        except Exception as e:

            print(
                'COMBINED RAZORPAY ORDER ERROR:',
                str(e)
            )

    # ==========================================
    # PAYMENT METHODS
    # ==========================================

    payment_methods = [
        ('upi', '📱', 'UPI'),
    ]

    status_videos = order.status_videos.filter(
        video__isnull=False
    ).exclude(
        video=''
    ).order_by('-uploaded_at')

    # ==========================================
    # RENDER PAGE
    # ==========================================

    return render(
        request,
        'order_detail.html',
        {
            'order': order,
            'customer': customer,
            'display_delivery_type': display_delivery_type,

            # ORDER ITEMS
            'items': items,
            'subtotal': subtotal,
            'steps': steps,
            'gst_enabled': gst_enabled,
            'gst_rate': gst_rate,
            'gst_amount': gst_amount,
            'half_gst_rate': half_gst_rate,
            'cgst_amount': cgst_amount,
            'sgst_amount': sgst_amount,

            # PAYMENT HISTORY
            'transactions': transactions,

            # EXTRA CHARGES
            'extra_charge_logs': extra_charge_logs,
            'extra_charges': extra_charges,
            'status_videos': status_videos,

            # PRODUCT CHARGES
            'product_extra_charges': product_extra_charges,
            'product_extra_total': product_extra_total,
            'pending_product_charges': pending_product_charges,
            'pending_product_total': pending_product_total,

            # NORMAL EXTRA CHARGES
            'pending_normal_charges': pending_normal_charges,
            'normal_extra_total': normal_extra_total,

            # COMBINED PAYMENT
            'total_extra_pending': total_extra_pending,
            'total_payable': total_payable,

            # PAYMENT DETAILS
            'balance': balance,
            'payment_methods': payment_methods,
            'coupon_discount': coupon_discount,
            'applied_coupon': applied_coupon,

            # RAZORPAY
            'razorpay_order_id': razorpay_order_id,
            'razorpay_key_id': razorpay_key_id,
            'razorpay_amount': razorpay_amount,

            # PAYMENT MESSAGES
            'payment_success': request.GET.get(
                'payment_success', ''
            ),

            'payment_error': request.GET.get(
                'payment_error', ''
            ),
        }
    )
# ── 3. RAZORPAY VERIFY ────────────────────────────────────────────────────────
@csrf_exempt
def razorpay_verify(request):
    if request.method != 'POST':
        return JsonResponse({
            'success': False,
            'message': 'POST required.'
        }, status=405)
    try:
        import json
        from decimal import Decimal
        from django.db import transaction
        from django.db.models import Sum

        data = json.loads(request.body)

        rz_payment_id = data.get('razorpay_payment_id', '')
        rz_order_id = data.get('razorpay_order_id', '')
        rz_signature = data.get('razorpay_signature', '')

        if not all([
            rz_payment_id,
            rz_order_id,
            rz_signature
        ]):
            return JsonResponse({
                'success': False,
                'message': 'Missing payment parameters.'
            }, status=400)

        # ==========================================
        # VERIFY RAZORPAY SIGNATURE
        # ==========================================

        if not verify_razorpay_sig(
            rz_order_id,
            rz_payment_id,
            rz_signature
        ):
            return JsonResponse({
                'success': False,
                'message': 'Payment verification failed.'
            }, status=400)

        client = get_razorpay_client()

        # ==========================================
        # FETCH PAYMENT
        # ==========================================

        rz_payment = client.payment.fetch(rz_payment_id)

        if rz_payment.get('order_id') != rz_order_id:
            return JsonResponse({
                'success': False,
                'message': 'Payment order mismatch.'
            }, status=400)

        if rz_payment.get('status') != 'captured':
            return JsonResponse({
                'success': False,
                'message': 'Payment is not captured yet.'
            }, status=400)

        paid_amount = (
            Decimal(str(rz_payment.get('amount', 0))) /
            Decimal('100')
        )

        if paid_amount <= Decimal('0.00'):
            return JsonResponse({
                'success': False,
                'message': 'Invalid payment amount.'
            }, status=400)

        # ==========================================
        # FETCH RAZORPAY ORDER
        # ==========================================

        rz_order = client.order.fetch(rz_order_id)

        receipt = rz_order.get('receipt', '')

        order = ServiceOrder_db.objects.filter(
            order_id=receipt
        ).first()

        if not order:
            return JsonResponse({
                'success': False,
                'message': 'Order not found.'
            }, status=404)

        rz_notes = rz_order.get('notes') or {}

        # ==========================================
        # COMBINED ORDER + EXTRA CHARGES PAYMENT
        # ==========================================

        if rz_notes.get('payment_for') == 'combined_order_payment':

            if rz_notes.get('order_id') != order.order_id:
                return JsonResponse({
                    'success': False,
                    'message': 'Payment order mismatch.'
                }, status=400)

            normal_ids = [
                int(value)
                for value in rz_notes.get(
                    'normal_charge_ids', ''
                ).split(',')
                if value.strip().isdigit()
            ]

            product_ids = [
                int(value)
                for value in rz_notes.get(
                    'product_charge_ids', ''
                ).split(',')
                if value.strip().isdigit()
            ]

            base_balance = Decimal(
                rz_notes.get('base_balance', '0')
            )

            if base_balance < Decimal('0.00'):
                return JsonResponse({
                    'success': False,
                    'message': 'Invalid order balance.'
                }, status=400)

            with transaction.atomic():

                order = ServiceOrder_db.objects.select_for_update().get(
                    pk=order.pk
                )

                # ----------------------------------
                # DUPLICATE PAYMENT CHECK
                # ----------------------------------

                existing_txn = PaymentTransaction_db.objects.filter(
                    razorpay_payment_id=rz_payment_id
                ).first()

                already_paid_charges = ExtraCharge_db.objects.filter(
                    order=order,
                    razorpay_payment_id=rz_payment_id,
                    payment_status='Paid'
                ).count()

                if existing_txn or already_paid_charges:

                    if existing_txn and existing_txn.order_id != order.id:
                        return JsonResponse({
                            'success': False,
                            'message': 'Payment transaction mismatch.'
                        }, status=400)

                    return JsonResponse({
                        'success': True,
                        'redirect': (
                            f'/order/{order.order_id}/'
                            '?payment_success=Payment+received+successfully!'
                        )
                    })

                # ----------------------------------
                # FETCH PENDING NORMAL CHARGES
                # ----------------------------------

                normal_charges = list(
                    ExtraCharge_db.objects.select_for_update().filter(
                        pk__in=normal_ids,
                        order=order,
                        product__isnull=True,
                        is_sent_to_customer=True,
                        payment_status='Pending'
                    )
                )

                # ----------------------------------
                # FETCH PENDING PRODUCT CHARGES
                # ----------------------------------

                product_charges = list(
                    ExtraCharge_db.objects.select_for_update().filter(
                        pk__in=product_ids,
                        order=order,
                        product__isnull=False,
                        is_sent_to_customer=True,
                        payment_status='Pending'
                    )
                )

                if (
                    len(normal_charges) != len(normal_ids)
                    or len(product_charges) != len(product_ids)
                ):
                    return JsonResponse({
                        'success': False,
                        'message': (
                            'Some charges are no longer pending. '
                            'Please refresh the page.'
                        )
                    }, status=400)

                # ----------------------------------
                # VALIDATE CURRENT ORDER BALANCE
                # ----------------------------------

                current_balance = order.balance_due or Decimal('0.00')

                if current_balance != base_balance:
                    return JsonResponse({
                        'success': False,
                        'message': (
                            'Order balance changed. '
                            'Please refresh and try again.'
                        )
                    }, status=400)

                normal_total = sum(
                    (charge.amount for charge in normal_charges),
                    Decimal('0.00')
                )

                product_total = sum(
                    (charge.amount for charge in product_charges),
                    Decimal('0.00')
                )

                expected_total = base_balance

                razorpay_order_amount = int(
                    rz_order.get('amount', 0)
                )

                if (
                    expected_total != paid_amount
                    or int(expected_total * 100) != razorpay_order_amount
                ):
                    return JsonResponse({
                        'success': False,
                        'message': 'Payment amount mismatch.'
                    }, status=400)

                # ----------------------------------
                # CREATE MAIN ORDER TRANSACTION
                # ----------------------------------

                if base_balance > Decimal('0.00'):

                    last_txn = PaymentTransaction_db.objects.filter(
                        order=order
                    ).order_by('-transaction_no').first()

                    next_txn_no = (
                        last_txn.transaction_no + 1
                        if last_txn else 1
                    )

                    PaymentTransaction_db.objects.create(
                        order=order,
                        transaction_no=next_txn_no,
                        payment_type='full',
                        payment_method='upi',
                        amount=base_balance,
                        razorpay_payment_id=rz_payment_id,
                        razorpay_order_id=rz_order_id,
                        paid_by=(
                            order.customer.customer_name
                            if order.customer
                            else 'Customer'
                        )
                    )

                # ----------------------------------
                # UPDATE MAIN ORDER PAYMENT STATUS
                # ----------------------------------

                total_paid = PaymentTransaction_db.objects.filter(
                    order=order
                ).aggregate(
                    total=Sum('amount')
                )['total'] or Decimal('0.00')

                order.paid_amount = min(
                    total_paid,
                    order.grand_total
                )

                order.advance_amount = order.paid_amount

                if order.paid_amount >= order.grand_total:
                    order.payment_status = 'Paid'

                elif order.paid_amount > Decimal('0.00'):
                    order.payment_status = 'Advance'

                else:
                    order.payment_status = 'Pending'

                order.save()

                # ----------------------------------
                # MARK NORMAL + PRODUCT CHARGES PAID
                # ----------------------------------

                all_charge_ids = (
                    normal_ids + product_ids
                )

                if all_charge_ids:

                    ExtraCharge_db.objects.filter(
                        pk__in=all_charge_ids,
                        order=order
                    ).update(
                        payment_status='Paid',
                        razorpay_payment_id=rz_payment_id
                    )

            # ======================================
            # ACTIVITY LOG
            # ======================================

            log_activity(
                actor_name=(
                    order.customer.customer_name
                    if order.customer else 'Customer'
                ),
                action='PAYMENT',
                module='Payments',
                source='Customer',
                comment=(
                    f'Combined payment of ₹{paid_amount} received '
                    f'for order {order.order_id}. '
                    f'Payment ID: {rz_payment_id}. '
                    f'Order balance: ₹{base_balance}. '
                    f'Normal extra charges: ₹{normal_total}. '
                    f'Product charges: ₹{product_total}.'
                )
            )

            return JsonResponse({
                'success': True,
                'redirect': (
                    f'/order/{order.order_id}/'
                    '?payment_success=Payment+received+successfully!'
                )
            })

        # ==========================================
        # OLD PRODUCT-ONLY PAYMENT SUPPORT
        # ==========================================

        if rz_notes.get('payment_for') == 'product_extra':

            if rz_notes.get('order_id') != order.order_id:
                return JsonResponse({
                    'success': False,
                    'message': 'Product payment order mismatch.'
                }, status=400)

            charge_ids = [
                int(value)
                for value in rz_notes.get(
                    'charge_ids', ''
                ).split(',')
                if value.strip().isdigit()
            ]

            if not charge_ids:
                return JsonResponse({
                    'success': False,
                    'message': 'Product charge details missing.'
                }, status=400)

            with transaction.atomic():

                charges = list(
                    ExtraCharge_db.objects.select_for_update().filter(
                        pk__in=charge_ids,
                        order=order,
                        product__isnull=False,
                        is_sent_to_customer=True,
                        payment_status='Pending'
                    )
                )

                if not charges:

                    already_paid = ExtraCharge_db.objects.filter(
                        pk__in=charge_ids,
                        order=order,
                        razorpay_payment_id=rz_payment_id,
                        payment_status='Paid'
                    ).exists()

                    if already_paid:
                        return JsonResponse({
                            'success': True,
                            'redirect': (
                                f'/order/{order.order_id}/'
                                '?payment_success=Product+payment+received!'
                            )
                        })

                    return JsonResponse({
                        'success': False,
                        'message': 'No pending product charges found.'
                    }, status=400)

                expected_amount = sum(
                    (charge.amount for charge in charges),
                    Decimal('0.00')
                )

                if (
                    expected_amount != paid_amount
                    or int(expected_amount * 100) != int(
                        rz_order.get('amount', 0)
                    )
                ):
                    return JsonResponse({
                        'success': False,
                        'message': 'Product payment amount mismatch.'
                    }, status=400)

                ExtraCharge_db.objects.filter(
                    pk__in=[charge.pk for charge in charges],
                    order=order
                ).update(
                    payment_status='Paid',
                    razorpay_payment_id=rz_payment_id
                )

            log_activity(
                actor_name=(
                    order.customer.customer_name
                    if order.customer else 'Customer'
                ),
                action='PAYMENT',
                module='Payments',
                source='Customer',
                comment=(
                    f'Product charge payment of ₹{paid_amount} received '
                    f'for order {order.order_id}. '
                    f'Payment ID: {rz_payment_id}.'
                )
            )

            return JsonResponse({
                'success': True,
                'redirect': (
                    f'/order/{order.order_id}/'
                    '?payment_success=Product+payment+received!'
                )
            })

        # ==========================================
        # NORMAL ORDER PAYMENT (OLD FLOW)
        # ==========================================

        updated_extra_charges = 0

        with transaction.atomic():

            order = ServiceOrder_db.objects.select_for_update().get(
                pk=order.pk
            )

            existing_txn = PaymentTransaction_db.objects.filter(
                razorpay_payment_id=rz_payment_id
            ).first()

            if not existing_txn:

                last_txn = PaymentTransaction_db.objects.filter(
                    order=order
                ).order_by('-transaction_no').first()

                next_txn_no = (
                    last_txn.transaction_no + 1
                    if last_txn else 1
                )

                payment_type = (
                    'full'
                    if paid_amount >= order.grand_total
                    else 'advance'
                )

                PaymentTransaction_db.objects.create(
                    order=order,
                    transaction_no=next_txn_no,
                    payment_type=payment_type,
                    payment_method='upi',
                    amount=paid_amount,
                    razorpay_payment_id=rz_payment_id,
                    razorpay_order_id=rz_order_id,
                    paid_by=(
                        order.customer.customer_name
                        if order.customer else 'Customer'
                    )
                )

            elif existing_txn.order_id != order.id:

                return JsonResponse({
                    'success': False,
                    'message': 'Payment transaction mismatch.'
                }, status=400)

            total_paid = PaymentTransaction_db.objects.filter(
                order=order
            ).aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0.00')

            order.paid_amount = min(
                total_paid,
                order.grand_total
            )

            order.advance_amount = order.paid_amount

            if order.paid_amount >= order.grand_total:
                order.payment_status = 'Paid'

            elif order.paid_amount > Decimal('0.00'):
                order.payment_status = 'Advance'

            else:
                order.payment_status = 'Pending'

            order.save()

            if total_paid >= order.grand_total:

                updated_extra_charges = ExtraCharge_db.objects.filter(
                    order=order,
                    product__isnull=True,
                    payment_status='Pending'
                ).update(
                    payment_status='Paid'
                )

        log_activity(
            actor_name=(
                order.customer.customer_name
                if order.customer else 'Customer'
            ),
            action='PAYMENT',
            module='Payments',
            source='Customer',
            comment=(
                f'Online payment of ₹{paid_amount} received '
                f'for order {order.order_id}. '
                f'Payment ID: {rz_payment_id}. '
                f'Payment Status: {order.payment_status}. '
                f'Extra Charges marked Paid: {updated_extra_charges}.'
            )
        )

        return JsonResponse({
            'success': True,
            'redirect': (
                f'/order/{order.order_id}/'
                '?payment_success=Payment+received+successfully!'
            )
        })

    except Exception as e:

        return JsonResponse({
            'success': False,
            'message': str(e)
        }, status=500)


# ── 4. STATIC PAGES ───────────────────────────────────────────────────────────

def privacy_policy(request):
    return render(request, 'privacy_policy.html')

def terms_and_conditions(request):
    return render(request, 'terms_and_conditions.html')

def shipping_policy(request):
    return render(request, 'shipping_policy.html')

def return_refund_policy(request):
    return render(request, 'return_refund_policy.html')

def about_us(request):
    return render(request, 'about_us.html')


# def contact_us(request):
#     form_success = False
#     form_error   = None
#     form_data    = {}

#     if request.method == 'POST':
#         name    = request.POST.get('name', '').strip()
#         phone   = request.POST.get('phone', '').strip()
#         email   = request.POST.get('email', '').strip()
#         subject = request.POST.get('subject', '').strip()
#         message = request.POST.get('message', '').strip()

#         form_data = {'name': name, 'phone': phone, 'email': email, 'subject': subject, 'message': message}

#         if not all([name, phone, email, message]):
#             form_error = 'All fields are required.'
#         else:
#             # TODO: send email / save to model
#             form_success = True
#             form_data    = {}

#     return render(request, 'contact_us.html', {
#         'form_success': form_success,
#         'form_error':   form_error,
#         'form_data':    form_data,
#     })


def support(request):
    form_success = False
    form_error   = None
    form_data    = {}

    if request.method == 'POST':
        name    = request.POST.get('name',    '').strip()
        phone   = request.POST.get('phone',   '').strip()
        email   = request.POST.get('email',   '').strip()
        message = request.POST.get('message', '').strip()

        if not all([name, phone, email, message]):
            form_error = 'All fields are required.'
            form_data  = {'name': name, 'phone': phone, 'email': email, 'message': message}
        else:
            SupportMessage_db.objects.create(
                name=name, phone=phone, email=email, message=message
            )
            log_activity(
                actor_name=name,
                action="CREATE",
                module="Support",
                source="Customer",
                comment=(
                    f"Support message submitted by {name}. "
                    f"Phone: {phone}. Email: {email}."
                )
            )

            form_success = True
            

    return render(request, 'support.html', {
        'form_success': form_success,
        'form_error':   form_error,
        'form_data':    form_data,
    })



def submit_review(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'POST required'}, status=405)

    try:
        data        = json.loads(request.body)
        item_id     = data.get('item_id')
        order_id    = data.get('order_id')
        rating      = int(data.get('rating', 0))
        review_text = data.get('review_text', '').strip()

        if not (1 <= rating <= 5):
            return JsonResponse({'success': False, 'message': 'Rating must be between 1 and 5.'})

        order = ServiceOrder_db.objects.get(order_id=order_id)

        if order.order_status != 'Delivered':
            return JsonResponse({'success': False, 'message': 'Reviews only allowed for delivered orders.'})

        order_item = ServiceOrderItem_db.objects.get(id=item_id, order=order)

        review, created = ServiceOrderReview_db.objects.update_or_create(
            order=order,
            order_item=order_item,
            customer=order.customer,
            defaults={
                'rating':      rating,
                'review_text': review_text or None,
            }
        )
        log_activity(
            actor_name=(
                order.customer.customer_name
                if order.customer
                else "Customer"
            ),
            action="CREATE" if created else "UPDATE",
            module="Reviews",
            source="Customer",
            comment=(
                f"Review {'submitted' if created else 'updated'} "
                f"for order {order.order_id}. "
                f"Rating: {rating}/5."
            )
        )
        msg = 'Review submitted!' if created else 'Review updated!'
        return JsonResponse({'success': True, 'message': msg})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Order not found.'}, status=404)
    except ServiceOrderItem_db.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Item not found.'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


def contact_us(request):
    form_success = False
    form_error   = None
    form_data    = {}

    if request.method == 'POST':
        name    = request.POST.get('name',    '').strip()
        phone   = request.POST.get('phone',   '').strip()
        email   = request.POST.get('email',   '').strip()
        subject = request.POST.get('subject', '').strip()
        message = request.POST.get('message', '').strip()

        if not all([name, phone, email, subject, message]):
            form_error = 'All fields are required.'
            form_data  = {
                'name': name, 'phone': phone,
                'email': email, 'subject': subject, 'message': message,
            }
        else:
            ContactEnquiry_db.objects.create(
                name=name, phone=phone, email=email,
                subject=subject, message=message,
            )
            log_activity(
                actor_name=name,
                action="CREATE",
                module="Contact Enquiry",
                source="Customer",
                comment=(
                    f"Contact enquiry submitted by {name}. "
                    f"Subject: {subject}."
                )
            )
            form_success = True

    return render(request, 'contact_us.html', {
        'form_success': form_success,
        'form_error':   form_error,
        'form_data':    form_data,
    })
def services(request):
    return render(request, 'service.html')

def page_404(request):
    return render(request, '404_page.html')



def dummy_tracking_page(request, order_id):

    order = (
        ServiceOrder_db.objects
        .select_related('customer')
        .filter(order_id=order_id)
        .first()
    )

    if not order:
        raise Http404("Order not found.")

    context = {
        'order': order,
    }

    return render(
        request,
        'dummy_tracking.html',
        context
    )