from functools import wraps
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from app.models import *
from django.db.models import Q, Sum, Count, Max
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import timedelta
from django.db.models.functions import Coalesce
from decimal import Decimal
from django.http import JsonResponse
import razorpay
import json
import hmac
import hashlib
from django.conf import settings
from django.db.models import Avg, Count, Q
from app.utils import log_activity
from decimal import Decimal, ROUND_HALF_UP
import calendar
from datetime import date
from django.urls import reverse


razorpay_client = razorpay.Client(
    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
)

RZ_FEE_RATE = settings.RAZORPAY_FEE_RATE
RZ_GST_RATE = settings.RAZORPAY_GST_RATE

def calculate_gateway_fee(base_amount):
    from decimal import ROUND_HALF_UP
    amount = Decimal(str(base_amount))
    fee    = (amount * RZ_FEE_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    gst    = (fee    * RZ_GST_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    total  = (amount + fee + gst).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return fee, gst, total


# ─────────────────────────────────────────────
# LOGIN REQUIRED DECORATOR
# ─────────────────────────────────────────────
def store_login_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.session.get('store_id'):
            return redirect('store_login')
        return view_func(request, *args, **kwargs)
    return wrapper


# ─────────────────────────────────────────────
# AUTH
# ─────────────────────────────────────────────
def store_login(request):
    if request.session.get('store_id'):
        return redirect('store_home')

    if request.method == 'POST':
        username    = request.POST.get('username', '').strip()
        password    = request.POST.get('password', '').strip()
        remember_me = request.POST.get('remember_me')

        try:
            store = Store_db.objects.get(username=username, is_active=True)
        except Store_db.DoesNotExist:
            return render(request, 'store/store_login.html',
                          {'error': 'Invalid username or password.'})

        if store.password != password:
            return render(request, 'store/store_login.html',
                          {'error': 'Invalid username or password.'})

        if store.status == 'inactive':
            return render(request, 'store/store_login.html',
                          {'error': 'Your account is inactive. Contact support.'})

        request.session['store_id']       = store.id
        request.session['store_username'] = store.username
        request.session['store_name']     = store.store_name
        request.session['store_code']     = store.store_code
        request.session['owner_name']     = store.owner_full_name
        log_activity(
            actor_name=store.store_name,
            action="LOGIN",
            module="Authentication",
            source="Store",
            comment=f"Store '{store.store_name}' logged in successfully."
        )

        if remember_me:
            request.session.set_expiry(60 * 60 * 24 * 30)
        else:
            request.session.set_expiry(0)

        return redirect('store_home')

    return render(request, 'store/store_login.html')


def store_logout(request):
    store_name = request.session.get('store_name', 'Store')

    if request.session.get('store_id'):
        log_activity(
            actor_name=store_name,
            action="LOGOUT",
            module="Authentication",
            source="Store",
            comment=f"Store '{store_name}' logged out."
        )

    request.session.flush()
    messages.success(request, 'You have been logged out.')
    return redirect('store_login')


# ─────────────────────────────────────────────
# HOME
# ─────────────────────────────────────────────
@store_login_required
def store_home(request):
    import json

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    today    = timezone.now().date()

    all_orders_qs = ServiceOrder_db.objects.filter(store=store)

    # Exclude refunded/cancelled from earnings
    total_earnings = (
        all_orders_qs
        .filter(created_at__date=today)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )

    store_sales = (
        all_orders_qs
        .filter(collection_point__isnull=True, created_at__date=today)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )

    cp_sales = (
        all_orders_qs
        .filter(collection_point__isnull=False, created_at__date=today)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )

    total_orders_count      = all_orders_qs.count()
    store_orders_count      = all_orders_qs.filter(collection_point__isnull=True).count()
    cp_orders_count         = all_orders_qs.filter(collection_point__isnull=False).count()
    new_orders_count        = all_orders_qs.filter(order_status='Pending').count()
    completed_orders_count  = all_orders_qs.filter(order_status='Delivered').count()
    processing_orders_count = all_orders_qs.filter(order_status='Processing').count()

    store_pct = round((store_orders_count / total_orders_count * 100)
                      if total_orders_count else 0)
    cp_pct    = 100 - store_pct

    paid_orders_count     = all_orders_qs.filter(payment_status='Paid').count()
    advance_orders_count  = all_orders_qs.filter(payment_status='Advance').count()
    pending_payment_count = all_orders_qs.filter(payment_status='Pending').count()

    # Revenue figures exclude refunded
    paid_revenue = (
        all_orders_qs
        .filter(payment_status='Paid')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )
    advance_revenue = (
        all_orders_qs
        .filter(payment_status='Advance')
        .aggregate(t=Sum('advance_amount'))['t'] or Decimal('0')
    )
    pending_revenue = (
        all_orders_qs
        .filter(payment_status='Pending')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )

    payment_total = paid_orders_count + advance_orders_count + pending_payment_count
    paid_pct    = round((paid_orders_count    / payment_total * 100) if payment_total else 0)
    advance_pct = round((advance_orders_count / payment_total * 100) if payment_total else 0)
    pending_pct = 100 - paid_pct - advance_pct

    total_customers          = Customer_db.objects.filter(store=store).count()
    active_pc                = 100
    total_collection_points  = CollectionPoint_db.objects.filter(store=store).count()
    active_collection_points = CollectionPoint_db.objects.filter(
        store=store, is_active=True
    ).count()

    # Chart — exclude refunded/cancelled from daily revenue
    chart_data = []
    for i in range(6, -1, -1):
        d     = today - timedelta(days=i)
        total = (
            all_orders_qs
            .filter(created_at__date=d)
            .exclude(payment_status='Refunded')
            .exclude(order_status='Cancelled')
            .aggregate(t=Sum('total_amount'))['t'] or 0
        )
        label = 'Today' if i == 0 else d.strftime('%a %d')
        chart_data.append({'date': label, 'total': float(total)})

    chart_dates_json  = json.dumps([r['date']  for r in chart_data])
    chart_totals_json = json.dumps([r['total'] for r in chart_data])

    latest_transactions = (
        all_orders_qs.select_related('customer').order_by('-created_at')[:5]
    )

    return render(request, 'store/store_home.html', {
        'store':                       store,
        'total_earnings':              total_earnings,
        'store_sales':                 store_sales,
        'cp_sales':                    cp_sales,
        'total_orders_count':          total_orders_count,
        'store_orders_count':          store_orders_count,
        'cp_orders_count':             cp_orders_count,
        'store_pct':                   store_pct,
        'cp_pct':                      cp_pct,
        'new_orders_count':            new_orders_count,
        'completed_orders_count':      completed_orders_count,
        'processing_orders_count':     processing_orders_count,
        'paid_orders_count':           paid_orders_count,
        'advance_orders_count':        advance_orders_count,
        'pending_payment_count':       pending_payment_count,
        'paid_revenue':                paid_revenue,
        'advance_revenue':             advance_revenue,
        'pending_revenue':             pending_revenue,
        'paid_pct':                    paid_pct,
        'advance_pct':                 advance_pct,
        'pending_pct':                 pending_pct,
        'total_customers':             total_customers,
        'active_pc':                   active_pc,
        'total_collection_points':     total_collection_points,
        'active_collection_points':    active_collection_points,
        'chart_dates_json':            chart_dates_json,
        'chart_totals_json':           chart_totals_json,
        'latest_transactions':         latest_transactions,
    })


# ─────────────────────────────────────────────
# ANALYTICS
# ─────────────────────────────────────────────
@store_login_required
def store_analytics(request):
    import json

    store_id = request.session.get('store_id')

    if not store_id:
        return redirect('store_login')

    store = Store_db.objects.get(id=store_id)

    current_period = request.GET.get('period', 'last_week')
    today = timezone.now().date()

    # ---------------------------------------------------------
    # PERIOD FILTER
    # ---------------------------------------------------------
    if current_period == 'today':
        start_date = today
        chart_days = 1

    elif current_period == 'last_month':
        start_date = today - timedelta(days=30)
        chart_days = 30

    elif current_period == 'last_3_months':
        start_date = today - timedelta(days=90)
        chart_days = 90

    elif current_period == 'last_6_months':
        start_date = today - timedelta(days=180)
        chart_days = 180

    elif current_period == 'last_year':
        start_date = today - timedelta(days=365)
        chart_days = 365

    else:
        current_period = 'last_week'
        start_date = today - timedelta(days=6)
        chart_days = 7

    # ---------------------------------------------------------
    # STORE ORDERS
    # ---------------------------------------------------------
    orders_qs = ServiceOrder_db.objects.filter(
        store=store,
        created_at__date__gte=start_date,
        created_at__date__lte=today,
    )

    # ---------------------------------------------------------
    # TOTAL EARNINGS
    # Exclude refunded and cancelled orders
    # ---------------------------------------------------------
    total_earnings = (
        orders_qs
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(
            t=Sum('total_amount')
        )['t'] or Decimal('0')
    )

    # ---------------------------------------------------------
    # ORDER COUNTS
    # ---------------------------------------------------------
    total_orders_count = orders_qs.count()

    store_orders_count = orders_qs.filter(
        collection_point__isnull=True
    ).count()

    cp_orders_count = orders_qs.filter(
        collection_point__isnull=False
    ).count()

    # ---------------------------------------------------------
    # ORDER STATUS COUNTS
    # ---------------------------------------------------------
    pending_count = orders_qs.filter(
        order_status='Pending'
    ).count()

    verified_count = orders_qs.filter(
        order_status='verified'
    ).count()

    processing_count = orders_qs.filter(
        order_status='Processing'
    ).count()

    shipped_count = orders_qs.filter(
        order_status='Shipped'
    ).count()

    delivered_count = orders_qs.filter(
        order_status='Delivered'
    ).count()

    cancelled_count = orders_qs.filter(
        order_status='Cancelled'
    ).count()

    # ---------------------------------------------------------
    # PAYMENT / REVENUE
    # ---------------------------------------------------------
    paid_revenue = (
        orders_qs
        .filter(payment_status='Paid')
        .exclude(order_status='Cancelled')
        .aggregate(
            t=Sum('total_amount')
        )['t'] or Decimal('0')
    )

    advance_revenue = (
        orders_qs
        .filter(payment_status='Advance')
        .aggregate(
            t=Sum('advance_amount')
        )['t'] or Decimal('0')
    )

    pending_revenue = (
        orders_qs
        .filter(payment_status='Pending')
        .aggregate(
            t=Sum('total_amount')
        )['t'] or Decimal('0')
    )

    # ---------------------------------------------------------
    # DELIVERY TYPE
    # ---------------------------------------------------------
    store_pickup_count = orders_qs.filter(
        delivery_type='store'
    ).count()

    home_delivery_count = orders_qs.filter(
        delivery_type='home'
    ).count()

    # ---------------------------------------------------------
    # TOP CUSTOMERS
    # ---------------------------------------------------------
    top_customers = (
        orders_qs
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .values('customer__customer_name')
        .annotate(
            total_spent=Sum('total_amount')
        )
        .order_by('-total_spent')[:5]
    )

    # ---------------------------------------------------------
    # TOP SERVICES
    # ---------------------------------------------------------
    top_services = (
        ServiceOrderItem_db.objects
        .filter(
            order__store=store,
            order__created_at__date__gte=start_date,
            order__created_at__date__lte=today,
        )
        .exclude(order__payment_status='Refunded')
        .exclude(order__order_status='Cancelled')
        .values('service__service_name')
        .annotate(
            order_count=Count('id')
        )
        .order_by('-order_count')[:5]
    )

    # ---------------------------------------------------------
    # CHART DATA
    # ---------------------------------------------------------
    chart_dates = []
    chart_totals = []
    order_data = []
    customer_data = []

    if chart_days <= 30:
        step = 1
        fmt = '%d %b'

    elif chart_days <= 90:
        step = 7
        fmt = '%d %b'

    else:
        step = 30
        fmt = '%b %Y'

    d = start_date

    while d <= today:

        end_d = min(
            d + timedelta(days=step - 1),
            today
        )

        # Orders for this chart period
        day_orders = ServiceOrder_db.objects.filter(
            store=store,
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        )

        # Revenue
        day_total = (
            day_orders
            .exclude(payment_status='Refunded')
            .exclude(order_status='Cancelled')
            .aggregate(
                t=Sum('total_amount')
            )['t'] or Decimal('0')
        )

        # Order count
        day_count = day_orders.count()

        # New customers
        new_custs = Customer_db.objects.filter(
            store=store,
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        ).count()

        chart_dates.append(
            d.strftime(fmt)
        )

        chart_totals.append(
            float(day_total)
        )

        order_data.append(
            day_count
        )

        customer_data.append(
            new_custs
        )

        d += timedelta(days=step)

    # ---------------------------------------------------------
    # JSON DATA FOR CHARTS
    # ---------------------------------------------------------
    chart_dates_json = json.dumps(chart_dates)

    chart_totals_json = json.dumps(
        chart_totals
    )

    order_data_json = json.dumps(
        order_data
    )

    customer_data_json = json.dumps(
        customer_data
    )

    # ---------------------------------------------------------
    # STATUS CHART
    # ---------------------------------------------------------
    status_labels_json = json.dumps([
        'Pending',
        'Verified',
        'Processing',
        'Shipped',
        'Delivered',
        'Cancelled',
    ])

    status_values_json = json.dumps([
        pending_count,
        verified_count,
        processing_count,
        shipped_count,
        delivered_count,
        cancelled_count,
    ])

    # ---------------------------------------------------------
    # SERVICE CHART
    # ---------------------------------------------------------
    service_labels_json = json.dumps([
        s['service__service_name'].capitalize()
        for s in top_services
    ])

    service_values_json = json.dumps([
        s['order_count']
        for s in top_services
    ])

    # ---------------------------------------------------------
    # CUSTOMER CHART
    # ---------------------------------------------------------
    top_customer_labels_json = json.dumps([
        c['customer__customer_name']
        for c in top_customers
    ])

    top_customer_values_json = json.dumps([
        float(c['total_spent'])
        for c in top_customers
    ])

    # ---------------------------------------------------------
    # RENDER
    # ---------------------------------------------------------
    return render(
        request,
        'store/store_analytics.html',
        {
            'store': store,

            'current_period': current_period,

            'total_earnings': total_earnings,
            'total_orders_count': total_orders_count,

            'store_orders_count': store_orders_count,
            'cp_orders_count': cp_orders_count,

            'pending_count': pending_count,
            'verified_count': verified_count,
            'processing_count': processing_count,
            'shipped_count': shipped_count,
            'delivered_count': delivered_count,
            'cancelled_count': cancelled_count,

            'paid_revenue': paid_revenue,
            'advance_revenue': advance_revenue,
            'pending_revenue': pending_revenue,

            'store_pickup_count': store_pickup_count,
            'home_delivery_count': home_delivery_count,

            'top_customers': top_customers,
            'top_services': top_services,

            'chart_dates_json': chart_dates_json,
            'chart_totals_json': chart_totals_json,
            'order_data_json': order_data_json,
            'customer_data_json': customer_data_json,

            'status_labels_json': status_labels_json,
            'status_values_json': status_values_json,

            'service_labels_json': service_labels_json,
            'service_values_json': service_values_json,

            'top_customer_labels_json': top_customer_labels_json,
            'top_customer_values_json': top_customer_values_json,
        }
    )


@store_login_required
def customer_lookup(request):
    store_id = request.session.get('store_id')
    phone    = request.GET.get('phone', '').strip()

    if not phone or len(phone) != 10:
        return JsonResponse({'found': False})

    try:
        store    = Store_db.objects.get(id=store_id)
        customer = Customer_db.objects.get(store=store, phone=phone)

        # Get last order for delivery prefill
        last_order = ServiceOrder_db.objects.filter(
            store=store, customer=customer
        ).order_by('-created_at').first()

        return JsonResponse({
            'found':           True,
            'customer_name':   customer.customer_name,
            'phone':           customer.phone,
            'email':           customer.email or '',
            'address':         customer.address or '',
            'delivery_city':    last_order.delivery_city    if last_order else '',
            'delivery_pincode': last_order.delivery_pincode if last_order else '',
            'delivery_address': last_order.delivery_address if last_order else '',
            'delivery_type':    last_order.delivery_type    if last_order else 'store',
        })
    except Customer_db.DoesNotExist:
        return JsonResponse({'found': False})


# ─────────────────────────────────────────────
# SCAN
# ─────────────────────────────────────────────
@store_login_required
def store_scan(request):
    return render(request, 'store/store_scan.html')


@store_login_required
def store_scan_lookup(request):
    from urllib.parse import urlparse, parse_qs

    raw = request.GET.get('barcode', '').strip()

    if not raw:
        return JsonResponse({'status': 'not_found'})

    if raw.startswith('http://') or raw.startswith('https://'):
        try:
            parsed = urlparse(raw)
            params = parse_qs(parsed.query)
            barcode = params.get('barcode', [None])[0]

            if not barcode:
                return JsonResponse({'status': 'not_found'})

        except Exception:
            return JsonResponse({'status': 'not_found'})
    else:
        barcode = raw

    barcode = barcode.strip()

    try:
        scanner = Scanner_db.objects.select_related(
            'current_order'
        ).get(
            scanner_label=barcode
        )

    except Scanner_db.DoesNotExist:
        return JsonResponse({
            'status': 'not_found',
            'message': f'Tag "{barcode}" not recognised.'
        })

    # Get the currently logged-in store
    store_id = request.session.get('store_id')

    if not store_id:
        return JsonResponse({
            'status': 'error',
            'message': 'Store session not found. Please login again.'
        })

    # ---------------------------------------------------------
    # TAG HAS AN EXISTING ORDER
    # ---------------------------------------------------------
    if scanner.current_order:

        order = scanner.current_order

        # Check whether this order belongs to the current store
        if order.store_id == store_id:

            return JsonResponse({
                'status': 'found',
                'order_id': order.order_id,
                'redirect_url': reverse('store_order_detail', args=[order.order_id]),
            })

        # Order exists, but belongs to another store
        return JsonResponse({
            'status': 'already_exists',
            'message': (
                f'This tag already has an existing order '
                f'({order.order_id}) and is not associated with this store.'
            ),
        })

    # ---------------------------------------------------------
    # TAG EXISTS BUT HAS NO CURRENT ORDER
    # ---------------------------------------------------------
    return JsonResponse({
        'status': 'no_order',
        'redirect_url': f'/store/order/new/?scanner={barcode}',
    })
# ─────────────────────────────────────────────
# ALL ORDERS
# ─────────────────────────────────────────────
@store_login_required
def all_orders(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get('status', 'all')
    query         = request.GET.get('q', '').strip()
    from_date     = request.GET.get('from_date', '')
    to_date       = request.GET.get('to_date', '')

    orders = (
        ServiceOrder_db.objects
        .filter(store=store)
        .select_related('customer', 'service', 'collection_point')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

    if active_status != 'all':
        orders = orders.filter(order_status=active_status)
    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query)
        )
    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    all_store_orders = ServiceOrder_db.objects.filter(store=store)

    # Exclude refunded/cancelled from revenue KPI
    total_revenue = (
        all_store_orders
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(total=Sum('total_amount'))['total'] or 0
    )

    total_orders    = all_store_orders.count()
    pending_count   = all_store_orders.filter(order_status='Pending').count()
    delivered_count = all_store_orders.filter(order_status='Delivered').count()

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    page_obj    = paginator.get_page(page_number)

    for order in page_obj:
        if order.items.exists():
            order.services_str = ', '.join(
                item.service.get_service_name_display()
                for item in order.items.all()
                if item.service
            )
        elif order.service:
            order.services_str = order.service.get_service_name_display()
        else:
            order.services_str = '—'

        order.pay_label   = order.payment_status
        grand_total       = order.total_amount

        if order.payment_status == 'Refunded':
            order.paid_display = grand_total
        elif order.payment_status == 'Paid':
            order.paid_display = grand_total
        elif order.payment_status == 'Advance':
            order.paid_display = order.advance_amount
        else:
            order.paid_display = 0

        order.balance_display = max(grand_total - order.paid_display, 0)

    return render(request, 'store/store_all_orders.html', {
        'orders':          page_obj,
        'active_status':   active_status,
        'query':           query,
        'from_date':       from_date,
        'to_date':         to_date,
        'total_revenue':   total_revenue,
        'total_orders':    total_orders,
        'pending_count':   pending_count,
        'delivered_count': delivered_count,
    })


@store_login_required
def store_orderss(request):
    store_id = request.session.get("store_id")
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get("status", "all")
    query         = request.GET.get("q", "").strip()
    from_date     = request.GET.get("from_date", "")
    to_date       = request.GET.get("to_date", "")

    orders = ServiceOrder_db.objects.filter(
        store=store, order_type="store"
    ).select_related("customer", "service", "service__category").order_by("-created_at")

    if active_status != "all":
        orders = orders.filter(order_status=active_status)
    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query)
        )
    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    base_qs = ServiceOrder_db.objects.filter(store=store, order_type="store")

    # Exclude refunded/cancelled from revenue
    total_revenue = (
        base_qs
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(total=Sum("total_amount"))["total"] or 0
    )

    total_orders    = base_qs.count()
    pending_count   = base_qs.filter(order_status="Pending").count()
    delivered_count = base_qs.filter(order_status="Delivered").count()

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get("page")
    orders      = paginator.get_page(page_number)

    return render(request, "store/store_orders.html", {
        "orders":          orders,
        "active_status":   active_status,
        "query":           query,
        "from_date":       from_date,
        "to_date":         to_date,
        "total_revenue":   total_revenue,
        "total_orders":    total_orders,
        "pending_count":   pending_count,
        "delivered_count": delivered_count,
    })


# ─────────────────────────────────────────────
# ORDER DETAIL
# ─────────────────────────────────────────────

@store_login_required
def store_order_detail(request, order_id):
    store_id = request.session.get("store_id")

    try:
        store = Store_db.objects.get(id=store_id)
    except Store_db.DoesNotExist:
        request.session.flush()
        return redirect("store_login")

    try:
        order = (
            ServiceOrder_db.objects
            .select_related(
                "customer",
                "service",
                "service__category",
                "collection_point",
                "scanner",
            )
            .prefetch_related(
                "items__service",
                "items__service__category",
                "media",
                "transactions",
                "sc_status_updates",
                "status_logs",
                "extra_charges",
            )
            .get(
                order_id=order_id,
                store=store,
            )
        )
    except ServiceOrder_db.DoesNotExist:
        messages.error(
            request,
            f"Order {order_id} was not found for this store."
        )
        return redirect("store_orders")

    if request.method == "POST":
        action = request.POST.get("action", "").strip()
        

        if action == "cancel_order":
            protected_statuses = (
                "Delivered",
                "Cancelled",
                "Processing",
                "Shipped",
            )
            if order.order_type != "store":
                messages.error(
                    request,
                    "Only Store-created orders can be cancelled."
                )
                return redirect(
                    "store_order_detail",
                    order_id=order_id,
                )
            if order.order_status not in protected_statuses:
                order.order_status = "Cancelled"
                order.save(update_fields=["order_status"])

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status="Cancelled",
                    payment_status=order.payment_status,
                    note="Cancelled by store.",
                    updated_by=request.session.get(
                        "store_name",
                        "Store",
                    ),
                )

                log_activity(
                    actor_name=request.session.get("store_name", "Store"),
                    action="UPDATE",
                    module="Orders",
                    source="Store",
                    comment=f"Order #{order.order_id} cancelled by Store."
                )

                messages.success(
                    request,
                    f"Order {order.order_id} cancelled successfully.",
                )
            else:
                messages.error(
                    request,
                    f"Order cannot be cancelled — current status: {order.order_status}.",
                )

        return redirect(
            "store_order_detail",
            order_id=order_id,
        )

    timeline_events = []

    for log in order.status_logs.all():
        timeline_events.append({
            "type": "log",
            "created_at": log.created_at,
            "obj": log,
        })

    for update in order.sc_status_updates.all():
        timeline_events.append({
            "type": "sc",
            "created_at": update.created_at,
            "obj": update,
        })

    timeline_events.sort(
        key=lambda x: x["created_at"],
        reverse=True,
    )

    total_paid_txn = (
        order.transactions.aggregate(
            t=Sum("amount")
        )["t"]
        or Decimal("0")
    )

    last_txn = (
        order.transactions
        .order_by("transaction_no")
        .last()
    )

    store_can_edit = (
        order.order_type == "store"
        and order.order_status in ("Pending", "verified")
    )

    grand_total = Decimal(
        str(order.total_amount or 0)
    )
    coupon_discount = Decimal(
        str(order.discount_amount or 0)
    )

    applied_coupon = order.coupon

    paid_amount = Decimal(
        str(total_paid_txn or 0)
    )

    if paid_amount <= 0 and order.payment_status == "Paid":
        paid_amount = grand_total

    balance_due = max(
        grand_total - paid_amount,
        Decimal("0.00"),
    )

    order_items = list(
        order.items.all()
    )

    services = []

    for item in order_items:
        if not item.service:
            continue

        quantity = int(
            item.quantity or 1
        )

        price = Decimal(
            str(item.price or 0)
        )

        services.append({
            "service": item.service,
            "name": item.service.get_service_name_display(),
            "price": price,
            "quantity": quantity,
            "subtotal": price * quantity,
        })

    if not services and order.service:
        service_price = Decimal(
            str(order.service.service_price or 0)
        )

        services.append({
            "service": order.service,
            "name": order.service.get_service_name_display(),
            "price": service_price,
            "quantity": 1,
            "subtotal": service_price,
        })

    services_subtotal = sum(
        (
            item["subtotal"]
            for item in services
        ),
        Decimal("0.00"),
    )
    # ==========================================
    # GST CALCULATION
    # ==========================================

    gst_enabled = False
    gst_rate = Decimal("0.00")
    gst_amount = Decimal("0.00")
    half_gst_rate = Decimal("0.00")
    cgst_amount = Decimal("0.00")
    sgst_amount = Decimal("0.00")

    gst_settings = GSTSettings.objects.first()

    if gst_settings and gst_settings.gst_enabled:

        gst_enabled = True

        gst_rate = Decimal(str(gst_settings.default_gst_rate))

        # Service Subtotal + Delivery Charge
        gst_base_amount = max(
            Decimal("0.00"),
            services_subtotal
            + (order.delivery_charge or Decimal("0.00"))
            - coupon_discount
        )

        if gst_settings.price_includes_gst:

            gst_amount = (
                gst_base_amount * gst_rate /
                (Decimal("100") + gst_rate)
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

        else:

            gst_amount = (
                gst_base_amount * gst_rate / Decimal("100")
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

        half_gst_rate = gst_rate / Decimal("2")

        cgst_amount = (
            gst_amount / Decimal("2")
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        sgst_amount = gst_amount - cgst_amount

    transactions = list(
        order.transactions.all().order_by(
            "-transaction_no",
            "-created_at",
        )
    )

    collection_point = getattr(
        order,
        "collection_point",
        None,
    )

    scanner = getattr(
        order,
        "scanner",
        None,
    )

    scanner_label = getattr(
        order,
        "scanner_label_used",
        None,
    )

    scanner_code = getattr(
        order,
        "scanner_code_used",
        None,
    )

    if not scanner_label and scanner:
        scanner_label = getattr(
            scanner,
            "scanner_label",
            None,
        )

    if not scanner_code and scanner:
        scanner_code = getattr(
            scanner,
            "scanner_code",
            None,
        )

    delivery_type_display = "Store Pickup"

    if getattr(order, "delivery_type", None) == "home":
        delivery_type_display = "Home Delivery"

    media_files = list(
        order.media.all()
    )

    photos = [
        media
        for media in media_files
        if getattr(media, "media_type", "") == "photo"
    ]

    videos = [
        media
        for media in media_files
        if getattr(media, "media_type", "") == "video"
    ]

    order_source = (
        "Collection Point"
        if collection_point
        else "Store"
    )

    # EXTRA CHARGES - MANUAL + SENT PRODUCTS
    extra_charges = order.extra_charges.filter(
        product__isnull=True
    ).order_by('-created_at')
    # ==========================================
    # COMBINED BILL ITEMS
    # SERVICE + MANUAL EXTRA + SENT PRODUCTS
    # ==========================================

    bill_items = []

    # 1. SERVICE ITEMS
    for item in services:
        bill_items.append({
            'name': item['name'],
            'quantity': item['quantity'],
            'amount': item['subtotal'] or Decimal('0.00'),
        })

    # 2. MANUAL EXTRA CHARGES + SENT PRODUCTS
    for charge in extra_charges:

        if charge.product_id:
            item_name = charge.product_name or (
                charge.product.name if charge.product else 'Product'
            )
            quantity = charge.quantity or 1
        else:
            item_name = charge.reason or 'Extra Charge'
            quantity = 1

        bill_items.append({
            'name': item_name,
            'quantity': quantity,
            'amount': charge.amount or Decimal('0.00'),
        })

    # ==========================================
    # BILL SUBTOTAL
    # ==========================================

    subtotal = sum(
        (item['amount'] for item in bill_items),
        Decimal('0.00')
    )

    # ==========================================
    # GST CALCULATION FOR BILL
    # ==========================================

    gst_enabled = False
    gst_rate = Decimal('0.00')
    gst_amount = Decimal('0.00')
    half_gst_rate = Decimal('0.00')
    cgst_amount = Decimal('0.00')
    sgst_amount = Decimal('0.00')

    bill_grand_total = subtotal

    gst_settings = GSTSettings.objects.first()

    if gst_settings and gst_settings.gst_enabled:

        gst_enabled = True

        gst_rate = Decimal(str(gst_settings.default_gst_rate))

        # GST on complete bill subtotal
        gst_base_amount = max(
            Decimal("0.00"),
            subtotal - coupon_discount
        )

        if gst_settings.price_includes_gst:

            gst_amount = (
                gst_base_amount * gst_rate /
                (Decimal('100') + gst_rate)
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            bill_grand_total = gst_base_amount

        else:

            gst_amount = (
                gst_base_amount * gst_rate / Decimal('100')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            bill_grand_total = gst_base_amount + gst_amount

        half_gst_rate = gst_rate / Decimal('2')

        cgst_amount = (
            gst_amount / Decimal('2')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )

        sgst_amount = gst_amount - cgst_amount


    # PRODUCT EXTRA CHARGES
    product_extra_charges = order.extra_charges.filter(
        product__isnull=False
    ).select_related(
        'product'
    ).order_by('-created_at')

    # PRODUCT EXTRA CHARGES TOTAL
    product_extra_total = product_extra_charges.aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')

    # STATUS VIDEOS
    status_videos = order.status_videos.filter(
        video__isnull=False
    ).exclude(
        video=''
    ).order_by('-uploaded_at')

    context = {
        "order": order,
        "store": store,
        "customer": order.customer,
        "order_items": order_items,
        "services": services,
        "services_subtotal": services_subtotal,
        "transactions": transactions,
        "total_paid_txn": total_paid_txn,
        "paid_amount": paid_amount,
        "balance_due": balance_due,
        "grand_total": grand_total,
        "last_txn": last_txn,
        "timeline_events": timeline_events,
        "store_can_edit": store_can_edit,
        "collection_point": collection_point,
        "scanner": scanner,
        "scanner_label": scanner_label,
        "scanner_code": scanner_code,
        "delivery_type_display": delivery_type_display,
        "media_files": media_files,
        "photos": photos,
        "videos": videos,
        "order_source": order_source,
        "status_videos": status_videos,
        "extra_charges": extra_charges,
        "product_extra_charges": product_extra_charges,
        "product_extra_total": product_extra_total,
        "gst_enabled": gst_enabled,
        "gst_rate": gst_rate,
        "gst_amount": gst_amount,
        "half_gst_rate": half_gst_rate,
        "cgst_amount": cgst_amount,
        "sgst_amount": sgst_amount,
        "bill_items": bill_items,
        "subtotal": subtotal,
        "bill_grand_total": bill_grand_total,
        "coupon_discount": coupon_discount,
        "applied_coupon": applied_coupon,
    }

    return render(
        request,
        "store/store_order_detail.html",
        context,
    )


@store_login_required
def store_update_order_status(request, order_id):
    if request.method == "POST":
        store_id   = request.session.get("store_id")
        store      = Store_db.objects.get(id=store_id)
        order      = ServiceOrder_db.objects.get(order_id=order_id, store=store, order_type='store')
        new_status = request.POST.get("status")
        valid      = ["Pending", "verified", "Processing", "Shipped", "Delivered", "Cancelled"]
        if new_status in valid:
            old_status         = order.order_status
            order.order_status = new_status
            order.save()
            # ✅ FIX: Log every status change so the timeline always reflects it
            OrderStatusLog_db.objects.create(
                order          = order,
                order_status   = new_status,
                payment_status = order.payment_status,
                note           = f'Status changed from {old_status} to {new_status}.',
                updated_by     = request.session.get('store_name', 'Store'),
            )
            log_activity(
                actor_name=request.session.get('store_name', 'Store'),
                action="UPDATE",
                module="Orders",
                source="Store",
                comment=(
                    f"Order #{order.order_id} status changed "
                    f"from {old_status} to {new_status} by Store."
                )
            )
        else:
            messages.error(request, "Invalid status.")
    return redirect("store_order_detail", order_id=order_id)


# ─────────────────────────────────────────────
# CUSTOMER LIST
# ─────────────────────────────────────────────
@store_login_required
def store_customers(request):
    store_id   = request.session.get('store_id')
    store      = Store_db.objects.get(id=store_id)
    active_tab = request.GET.get('tab', 'all')
    query      = request.GET.get('q', '').strip()

    customers = Customer_db.objects.filter(store=store).annotate(
        actual_total_spent = Sum('orders__total_amount'),
        order_count        = Count('orders'),
        last_seen          = Max('orders__created_at'),
    ).order_by('-last_seen')

    thirty_days_ago = timezone.now() - timedelta(days=30)
    if active_tab == 'new':
        customers = customers.filter(created_at__gte=thirty_days_ago)
    elif active_tab == 'returning':
        customers = customers.filter(order_count__gt=1)

    if query:
        customers = customers.filter(
            Q(customer_name__icontains=query) |
            Q(email__icontains=query)          |
            Q(phone__icontains=query)          |
            Q(address__icontains=query)
        )

    total_customers = Customer_db.objects.filter(store=store).count()
    new_this_month  = Customer_db.objects.filter(
        store=store, created_at__gte=thirty_days_ago
    ).count()
    returning_count = Customer_db.objects.filter(store=store).annotate(
        oc=Count('orders')
    ).filter(oc__gt=1).count()

    # Exclude refunded/cancelled from total revenue KPI
    total_revenue = (
        ServiceOrder_db.objects
        .filter(store=store)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or 0
    )

    paginator   = Paginator(customers, 15)
    page_number = request.GET.get('page')
    customers   = paginator.get_page(page_number)

    return render(request, 'store/store_customers.html', {
        'customers':       customers,
        'active_tab':      active_tab,
        'query':           query,
        'total_customers': total_customers,
        'new_this_month':  new_this_month,
        'returning_count': returning_count,
        'total_revenue':   total_revenue,
    })


# ─────────────────────────────────────────────
# CUSTOMER DETAIL
# ─────────────────────────────────────────────
@store_login_required
def store_customer_detail(request, customer_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    customer = get_object_or_404(Customer_db, id=customer_id, store=store)

    orders = ServiceOrder_db.objects.filter(
        store=store, customer=customer
    ).select_related('service', 'service__category').order_by('-created_at')

    # Exclude refunded/cancelled from total spent
    total_spent = (
        orders
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )

    total_orders   = orders.count()
    delivered      = orders.filter(order_status='Delivered').count()
    pending_orders = orders.filter(order_status='Pending').count()
    refunded       = orders.filter(payment_status='Refunded').count()

    return render(request, 'store/store_customer_detail.html', {
        'customer':       customer,
        'orders':         orders,
        'total_spent':    total_spent,
        'total_orders':   total_orders,
        'completed':      delivered,
        'pending_orders': pending_orders,
        'refunded':       refunded,
    })


# ─────────────────────────────────────────────
# ORDER REPORT
# ─────────────────────────────────────────────
@store_login_required
def store_order_report(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    date_range     = request.GET.get('date_range', 'all')
    payment_status = request.GET.get('payment_status', '')
    order_status   = request.GET.get('order_status', '')
    start_date     = request.GET.get('start_date', '')
    end_date       = request.GET.get('end_date', '')
    search         = request.GET.get('search', '').strip()

    orders_qs = ServiceOrder_db.objects.filter(store=store).select_related(
        'customer', 'service'
    ).prefetch_related('items__service').order_by('-created_at')

    today = timezone.now().date()

    if start_date or end_date:
        if start_date:
            orders_qs = orders_qs.filter(created_at__date__gte=start_date)
        if end_date:
            orders_qs = orders_qs.filter(created_at__date__lte=end_date)
    else:
        if date_range == 'today':
            orders_qs = orders_qs.filter(created_at__date=today)
        elif date_range == '7d':
            orders_qs = orders_qs.filter(
                created_at__date__gte=today - timedelta(days=7)
            )
        elif date_range == '30d':
            orders_qs = orders_qs.filter(
                created_at__date__gte=today - timedelta(days=30)
            )

    if order_status:
        orders_qs = orders_qs.filter(order_status=order_status)
    if payment_status:
        orders_qs = orders_qs.filter(payment_status=payment_status)
    if search:
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=search)              |
            Q(customer__customer_name__icontains=search) |
            Q(customer__phone__icontains=search)       |
            Q(product_type__icontains=search)
        )

    order_rows = []
    for order in orders_qs:
        total = float(order.total_amount or 0)

        if order.payment_status == 'Refunded':
            amount_paid = 0.0
            pay_label   = 'Refunded'
            balance_due = 0.0
        elif order.payment_status == 'Paid':
            amount_paid = total
            pay_label   = 'Paid'
            balance_due = 0.0
        elif order.payment_status == 'Advance':
            amount_paid = float(order.advance_amount or 0)
            pay_label   = 'Advance'
            balance_due = round(total - amount_paid, 2)
        else:
            amount_paid = 0.0
            pay_label   = 'Pending'
            balance_due = total

        items = order.items.all()
        if items:
            services_str = ', '.join(
                i.service.get_service_name_display() for i in items if i.service
            )
        elif order.service:
            services_str = order.service.get_service_name_display()
        else:
            services_str = '—'

        order_rows.append({
            'order_id':      order.order_id,
            'customer':      order.customer,
            'product_type':  order.product_type,
            'services_str':  services_str,
            'order_status':  order.order_status,
            'pay_label':     pay_label,
            'total':         total,
            'amount_paid':   amount_paid,
            'balance_due':   balance_due,
            'date':          order.created_at,
            'delivery_type': order.delivery_type,
        })

    # Exclude refunded/cancelled from KPI totals
    revenue_rows  = [r for r in order_rows if r['pay_label'] != 'Refunded'
                     and r['order_status'] != 'Cancelled']
    refunded_rows = [r for r in order_rows if r['pay_label'] == 'Refunded']

    total_revenue   = sum(r['total'] for r in revenue_rows)
    total_paid      = sum(r['amount_paid'] for r in revenue_rows)
    total_balance   = sum(r['balance_due'] for r in revenue_rows)
    total_orders    = len(order_rows)
    total_refunded  = sum(r['total'] for r in refunded_rows)

    kpis = {
        'total_revenue':  total_revenue,
        'total_paid':     total_paid,
        'total_balance':  total_balance,
        'total_orders':   total_orders,
        'total_refunded': total_refunded,
    }

    return render(request, 'store/store_order_report.html', {
        'orders':         order_rows,
        'kpis':           kpis,
        'date_range':     date_range,
        'payment_status': payment_status,
        'order_status':   order_status,
        'start_date':     start_date,
        'end_date':       end_date,
        'search':         search,
    })


# ─────────────────────────────────────────────
# CUSTOMER REPORT
# ─────────────────────────────────────────────
@store_login_required
def store_customer_report(request):
    from django.db.models import DecimalField as DF, Case, When, F

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    filter_type = request.GET.get('filter_type', 'top_spenders')
    search      = request.GET.get('search', '').strip()
    start_date  = request.GET.get('start_date', '')
    end_date    = request.GET.get('end_date', '')

    date_filter   = Q()
    recent_filter = Q()

    if start_date:
        date_filter   &= Q(orders__created_at__date__gte=start_date)
        recent_filter &= Q(orders__created_at__date__gte=start_date)
    if end_date:
        date_filter   &= Q(orders__created_at__date__lte=end_date)
        recent_filter &= Q(orders__created_at__date__lte=end_date)

    # Exclude refunded/cancelled from amount calc
    paid_amount_expr = Sum(
        Case(
            When(
                Q(orders__payment_status='Paid') &
                ~Q(orders__order_status='Cancelled') &
                date_filter,
                then=F('orders__total_amount')
            ),
            When(
                Q(orders__payment_status='Advance') &
                date_filter,
                then=F('orders__advance_amount')
            ),
            default=0,
            output_field=DF()
        )
    )

    customers = Customer_db.objects.filter(store=store).annotate(
        total_spent = Coalesce(paid_amount_expr, Decimal('0'), output_field=DF()),
        order_count = Count('orders', filter=date_filter, distinct=True),
        last_seen   = Max('orders__created_at', filter=recent_filter),
    )

    if search:
        customers = customers.filter(
            Q(customer_name__icontains=search) |
            Q(phone__icontains=search)         |
            Q(email__icontains=search)         |
            Q(address__icontains=search)
        )

    if filter_type == 'most_ordered':
        customers = customers.order_by('-order_count', '-total_spent')
    elif filter_type == 'newest':
        customers = customers.order_by('-created_at')
    else:
        customers = customers.order_by('-total_spent', '-order_count')

    kpi_paid_expr = Sum(
        Case(
            When(
                Q(orders__payment_status='Paid') & ~Q(orders__order_status='Cancelled'),
                then=F('orders__total_amount')
            ),
            When(
                orders__payment_status='Advance',
                then=F('orders__advance_amount')
            ),
            default=0,
            output_field=DF()
        )
    )

    all_customers = Customer_db.objects.filter(store=store).annotate(
        total_spent = Coalesce(kpi_paid_expr, Decimal('0'), output_field=DF()),
        order_count = Count('orders', distinct=True),
    )

    total_customers        = all_customers.count()
    total_revenue_all_time = (
        all_customers.aggregate(t=Sum('total_spent'))['t'] or Decimal('0')
    )
    avg_spent_per_customer = (
        (total_revenue_all_time / total_customers) if total_customers else Decimal('0')
    )
    top_tier_customers = all_customers.filter(
        total_spent__gt=avg_spent_per_customer
    ).count()

    kpis = {
        'total_customers':        total_customers,
        'total_revenue_all_time': total_revenue_all_time,
        'avg_spent_per_customer': avg_spent_per_customer,
        'top_tier_customers':     top_tier_customers,
    }

    return render(request, 'store/store_customer_report.html', {
        'customers':   customers,
        'kpis':        kpis,
        'filter_type': filter_type,
        'search':      search,
        'start_date':  start_date,
        'end_date':    end_date,
    })


# ─────────────────────────────────────────────
# PAYMENTS
# ─────────────────────────────────────────────
@store_login_required
def create_razorpay_order(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        data   = json.loads(request.body)
        amount = int(data.get('amount', 0))
        if amount <= 0:
            return JsonResponse({'error': 'Invalid amount'}, status=400)

        rz_order = razorpay_client.order.create({
            'amount':          amount,
            'currency':        'INR',
            'receipt':         data.get('receipt', ''),
            'payment_capture': 1,
        })
        return JsonResponse({
            'id':       rz_order['id'],
            'amount':   rz_order['amount'],
            'currency': rz_order['currency'],
            'key':      settings.RAZORPAY_KEY_ID,
        })
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)



@store_login_required
def verify_razorpay_payment(request):

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    try:
        data = json.loads(request.body)

        rz_order_id = data.get('razorpay_order_id', '')
        rz_payment_id = data.get('razorpay_payment_id', '')
        rz_signature = data.get('razorpay_signature', '')

        # Verify Razorpay signature
        msg = f"{rz_order_id}|{rz_payment_id}".encode()
        secret = settings.RAZORPAY_KEY_SECRET.encode()

        generated = hmac.new(
            secret,
            msg,
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(generated, rz_signature):
            return JsonResponse({
                'success': False,
                'error': 'Invalid signature'
            }, status=400)

        store_id = request.session.get('store_id')
        store = Store_db.objects.get(id=store_id)

        order_id = data.get('order_id')
        payment_type = data.get('payment_type', 'full')

        order = ServiceOrder_db.objects.get(
            order_id=order_id,
            store=store,
            order_type='store'
        )

        from django.db import transaction

        with transaction.atomic():

            order = ServiceOrder_db.objects.select_for_update().get(
                pk=order.pk
            )

            # Prevent duplicate transaction
            existing_txn = PaymentTransaction_db.objects.filter(
                order=order,
                razorpay_payment_id=rz_payment_id
            ).first()

            if existing_txn:
                return JsonResponse({
                    'success': True,
                    'order_id': order.order_id
                })

            already_paid_sum = (
                PaymentTransaction_db.objects.filter(order=order)
                .aggregate(t=Sum('amount'))['t']
                or Decimal('0.00')
            )

            balance_due = max(
                Decimal(str(order.total_amount)) - already_paid_sum,
                Decimal('0.00')
            )

            if payment_type == 'full':

                if balance_due <= 0:
                    return JsonResponse({
                        'success': False,
                        'error': 'No balance amount is pending.'
                    }, status=400)

                txn_amount = balance_due

            elif payment_type == 'advance':

                amount_paid = Decimal(
                    str(data.get('amount_paid', '0'))
                )

                if amount_paid <= 0 or amount_paid > balance_due:
                    return JsonResponse({
                        'success': False,
                        'error': 'Invalid advance amount.'
                    }, status=400)

                txn_amount = amount_paid

            else:
                return JsonResponse({
                    'success': False,
                    'error': 'Invalid payment type.'
                }, status=400)

            txn_count = PaymentTransaction_db.objects.filter(
                order=order
            ).count()

            PaymentTransaction_db.objects.create(
                order=order,
                transaction_no=txn_count + 1,
                payment_type=payment_type,
                payment_method='upi',
                amount=txn_amount,
                razorpay_payment_id=rz_payment_id,
                razorpay_order_id=rz_order_id,
                paid_by=store.store_name,
            )

            # IMPORTANT: Update actual order payment values
            total_paid = already_paid_sum + txn_amount

            order.paid_amount = total_paid
            order.advance_amount = total_paid
            order.payment_method = 'online'

            # Model save() will now calculate correct payment_status
            order.save(
                update_fields=[
                    'paid_amount',
                    'advance_amount',
                    'payment_method',
                    'payment_status'
                ]
            )

            log_activity(
                actor_name=store.store_name,
                action="CREATE",
                module="Payments",
                source="Store",
                comment=(
                    f"Razorpay payment recorded for order "
                    f"#{order.order_id}. Type: {payment_type}. "
                    f"Amount: ₹{txn_amount}."
                )
            )

        return JsonResponse({
            'success': True,
            'order_id': order.order_id
        })

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Order not found'
        }, status=404)

    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)




@store_login_required
def record_cash_payment(request):

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    try:
        data = json.loads(request.body)

        store_id = request.session.get('store_id')
        store = Store_db.objects.get(id=store_id)

        order_id = data.get('order_id')
        payment_type = data.get('payment_type', 'full')

        order = ServiceOrder_db.objects.get(
            order_id=order_id,
            store=store,
            order_type='store'
        )

        from django.db import transaction

        with transaction.atomic():

            order = ServiceOrder_db.objects.select_for_update().get(
                pk=order.pk
            )

            already_paid_sum = (
                PaymentTransaction_db.objects.filter(order=order)
                .aggregate(t=Sum('amount'))['t']
                or Decimal('0.00')
            )

            balance_due = max(
                Decimal(str(order.total_amount)) - already_paid_sum,
                Decimal('0.00')
            )

            if balance_due <= 0:
                return JsonResponse({
                    'success': False,
                    'error': 'This order is already fully paid.'
                }, status=400)

            if payment_type == 'full':

                txn_amount = balance_due

            elif payment_type == 'advance':

                advance_amt = Decimal(
                    str(data.get('advance_amount', '0'))
                )

                if advance_amt <= 0 or advance_amt > balance_due:
                    return JsonResponse({
                        'success': False,
                        'error': 'Invalid advance amount.'
                    }, status=400)

                txn_amount = advance_amt

            else:
                return JsonResponse({
                    'success': False,
                    'error': 'Invalid payment type.'
                }, status=400)

            txn_count = PaymentTransaction_db.objects.filter(
                order=order
            ).count()

            PaymentTransaction_db.objects.create(
                order=order,
                transaction_no=txn_count + 1,
                payment_type=payment_type,
                payment_method='cash',
                amount=txn_amount,
                paid_by=store.store_name,
            )

            # Update actual paid amount
            total_paid = already_paid_sum + txn_amount

            order.paid_amount = total_paid
            order.advance_amount = total_paid
            order.payment_method = 'cash_on_hand'

            order.save(
                update_fields=[
                    'paid_amount',
                    'advance_amount',
                    'payment_method',
                    'payment_status'
                ]
            )

            log_activity(
                actor_name=store.store_name,
                action="CREATE",
                module="Payments",
                source="Store",
                comment=(
                    f"Cash payment recorded for order #{order.order_id}. "
                    f"Type: {payment_type}. Amount: ₹{txn_amount}."
                )
            )

        return JsonResponse({
            'success': True,
            'order_id': order.order_id
        })

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Order not found'
        }, status=404)

    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)
def validate_cp_coupon(
    coupon_code,
    services_subtotal,
    selected_services,
    delivery_type,
    customer=None
):
    if not coupon_code:
        return None, Decimal('0.00'), None

    coupon = DiscountCoupon_db.objects.filter(
        code__iexact=coupon_code.strip(),
        status='active'
    ).first()

    if not coupon:
        return None, Decimal('0.00'), 'Invalid coupon code.'

    today = timezone.localdate()

    if today < coupon.start_date:
        return None, Decimal('0.00'), 'Coupon is not active yet.'

    if today > coupon.expiry_date:
        return None, Decimal('0.00'), 'Coupon has expired.'

    if coupon.order_type != 'all':
        if coupon.order_type != delivery_type:
            return None, Decimal('0.00'), (
                'Coupon is not applicable for this delivery type.'
            )

    if services_subtotal < coupon.min_order_amount:
        return None, Decimal('0.00'), (
            f'Minimum order amount is ₹{coupon.min_order_amount}.'
        )

    if coupon.total_usage_limit is not None:
        if coupon.usages.count() >= coupon.total_usage_limit:
            return None, Decimal('0.00'), (
                'Coupon usage limit reached.'
            )

    if coupon.specific_services.exists():
        selected_ids = set(
            selected_services.values_list('id', flat=True)
        )

        allowed_ids = set(
            coupon.specific_services.values_list('id', flat=True)
        )

        if not selected_ids.intersection(allowed_ids):
            return None, Decimal('0.00'), (
                'Coupon is not applicable for selected services.'
            )

    if coupon.discount_type == 'percentage':
        discount = (
            services_subtotal * coupon.discount_value
            / Decimal('100')
        )

        if coupon.max_discount is not None:
            discount = min(discount, coupon.max_discount)

    else:
        discount = coupon.discount_value

    discount = max(
        Decimal('0.00'),
        min(discount, services_subtotal)
    ).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP
    )

    return coupon, discount, None

def validate_coupon_customer(coupon, customer):
    if not coupon:
        return None

    if not customer:
        if coupon.customer_type == 'existing':
            return 'Coupon is only for existing customers.'

        if coupon.specific_customers.exists():
            return 'Coupon is not available for this customer.'

        return None

    if coupon.specific_customers.exists():
        if not coupon.specific_customers.filter(
            pk=customer.pk
        ).exists():
            return 'Coupon is not available for this customer.'

    previous_orders = ServiceOrder_db.objects.filter(
        customer=customer
    ).exclude(order_status='Cancelled')

    if coupon.customer_type == 'new':
        if previous_orders.exists():
            return 'Coupon is only for new customers.'

    elif coupon.customer_type == 'existing':
        if not previous_orders.exists():
            return 'Coupon is only for existing customers.'

    usage_count = CouponUsage_db.objects.filter(
        coupon=coupon,
        customer=customer
    ).count()

    if usage_count >= coupon.per_customer_limit:
        return 'You have already reached the coupon usage limit.'

    return None
# ─────────────────────────────────────────────
# ORDER FORM (Create)
# ─────────────────────────────────────────────
@store_login_required
def store_order_form(request):

    store_id = request.session.get('store_id')
    store = Store_db.objects.get(id=store_id)

    services = Service_db.objects.filter(
        status=True
    ).select_related('category')

    categories = Category_db.objects.filter(
        status='active'
    ).order_by('category_name')

    coupons = DiscountCoupon_db.objects.filter(
        status='active',
        is_visible=True
    )

    scanner_label = request.GET.get('scanner', '').strip()

    if scanner_label:
        try:
            scanner_obj = Scanner_db.objects.select_related(
                'current_order'
            ).get(scanner_label=scanner_label)

            if scanner_obj.current_order:
                return redirect(
                    'store_edit_order',
                    order_id=scanner_obj.current_order.order_id
                )

        except Scanner_db.DoesNotExist:
            messages.warning(
                request,
                f'Scanner "{scanner_label}" not found.'
            )
            scanner_label = ''

    if request.method == 'POST':

        validate_only = request.POST.get('validate_only') == '1'

        scanner_label_post = request.POST.get(
            'scanner_label', ''
        ).strip()

        customer_name = request.POST.get(
            'customer_name', ''
        ).strip()

        phone = request.POST.get(
            'phone', ''
        ).strip()

        email = request.POST.get(
            'email', ''
        ).strip() or None

        address = request.POST.get(
            'address', ''
        ).strip() or None

        product_type = request.POST.get(
            'product_type', ''
        ).strip()

        product_brand = request.POST.get(
            'product_brand', ''
        ).strip() or None

        product_model = request.POST.get(
            'product_model', ''
        ).strip() or None

        product_color = request.POST.get(
            'product_color', ''
        ).strip() or None

        product_condition = request.POST.get(
            'product_condition', ''
        ).strip() or None

        service_ids = request.POST.getlist('service_id')

        coupon_code = request.POST.get(
            'coupon_code', ''
        ).strip().upper()

        special_instructions = request.POST.get(
            'special_instructions', ''
        ).strip() or None

        pickup_date = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None

        delivery_type = request.POST.get(
            'delivery_type', 'store'
        ).strip()

        delivery_city = request.POST.get(
            'delivery_city', ''
        ).strip() or None

        delivery_pincode = request.POST.get(
            'delivery_pincode', ''
        ).strip() or None

        delivery_address = request.POST.get(
            'delivery_address', ''
        ).strip() or None

        try:
            delivery_charge = Decimal(
                str(
                    round(
                        float(
                            request.POST.get(
                                'delivery_charge', '0'
                            ) or '0'
                        ),
                        2
                    )
                )
            )
        except (ValueError, TypeError):
            delivery_charge = Decimal('0.00')

        payment_method = request.POST.get(
            'payment_method', 'pending'
        )

        payment_type_val = request.POST.get(
            'payment_type', 'pending'
        )

        payment_done = (
            request.POST.get('payment_done', '0') == '1'
        )

        rz_payment_id = request.POST.get(
            'razorpay_payment_id', ''
        ) or None

        rz_order_id_post = request.POST.get(
            'razorpay_order_id', ''
        ) or None

        try:
            advance_amount = Decimal(
                str(
                    round(
                        float(
                            request.POST.get(
                                'advance_amount', '0'
                            ) or '0'
                        ),
                        2
                    )
                )
            )
        except (ValueError, TypeError):
            advance_amount = Decimal('0.00')

        apply_fee = (
            request.POST.get('apply_gateway_fee', '0') == '1'
            or payment_method == 'upi'
        )

        uploaded_files = request.FILES.getlist('product_media')

        errors = []

        if not customer_name:
            errors.append('Customer name is required.')

        if not phone or len(phone) != 10 or not phone.isdigit():
            errors.append(
                'A valid 10-digit phone number is required.'
            )

        if email:
            import re

            if not re.match(
                r'^[^\s@]+@[^\s@]+\.[^\s@]+$',
                email
            ):
                errors.append('Please enter a valid email address.')

        if not product_type:
            errors.append('Product category is required.')

        if not service_ids:
            errors.append('Please select at least one service.')

        if not delivery_city:
            errors.append('City is required.')

        if delivery_pincode and (
            not delivery_pincode.isdigit()
            or len(delivery_pincode) != 6
        ):
            errors.append(
                'Pincode must be exactly 6 digits.'
            )

        if delivery_type == 'home' and not delivery_address:
            errors.append(
                'Delivery address is required for home delivery.'
            )

        allowed_image_types = [
            'image/jpeg',
            'image/png',
            'image/webp'
        ]

        allowed_video_types = [
            'video/mp4',
            'video/quicktime',
            'video/x-msvideo'
        ]

        for f in uploaded_files:

            if f.content_type in allowed_image_types:

                if f.size > 10 * 1024 * 1024:
                    errors.append(
                        f'Image "{f.name}" exceeds 10 MB limit.'
                    )

            elif f.content_type in allowed_video_types:

                if f.size > 25 * 1024 * 1024:
                    errors.append(
                        f'Video "{f.name}" exceeds the 25 MB limit.'
                    )

            else:
                errors.append(
                    f'"{f.name}" is not a supported file type.'
                )

        # =========================================
        # BASIC FORM VALIDATION ERRORS
        # =========================================

        if errors:

            if validate_only:
                return JsonResponse({
                    'valid': False,
                    'errors': errors
                }, status=400)

            for err in errors:
                messages.error(request, err)

            return render(
                request,
                'store/store_order_form.html',
                {
                    'services': services,
                    'categories': categories,
                    'coupons': coupons,
                    'form_data': request.POST,
                    'selected_service_ids': service_ids,
                    'scanner_label': scanner_label_post,
                    'razorpay_key': settings.RAZORPAY_KEY_ID,
                }
            )

        # =========================================
        # VALIDATE SELECTED SERVICES
        # =========================================

        try:
            submitted_service_ids = {
                int(service_id)
                for service_id in service_ids
            }
        except (ValueError, TypeError):
            submitted_service_ids = set()

        selected_services = Service_db.objects.filter(
            id__in=submitted_service_ids,
            status=True
        ).select_related('category')

        valid_service_ids = set(
            selected_services.values_list('id', flat=True)
        )

        if (
            not valid_service_ids
            or valid_service_ids != submitted_service_ids
        ):

            error_message = 'Selected services are invalid.'

            if validate_only:
                return JsonResponse({
                    'valid': False,
                    'errors': [error_message]
                }, status=400)

            messages.error(request, error_message)

            return render(
                request,
                'store/store_order_form.html',
                {
                    'services': services,
                    'categories': categories,
                    'coupons': coupons,
                    'form_data': request.POST,
                    'selected_service_ids': service_ids,
                    'scanner_label': scanner_label_post,
                    'razorpay_key': settings.RAZORPAY_KEY_ID,
                }
            )

        # =========================================
        # SERVICE SUBTOTAL
        # =========================================

        service_total = sum(
            (
                Decimal(str(s.service_price))
                for s in selected_services
            ),
            Decimal('0.00')
        )

        # =========================================
        # COUPON VALIDATION ONLY - AJAX
        # =========================================

        if validate_only:

            discount_amount = Decimal('0.00')
            validated_coupon = None
            coupon_error = None

            if coupon_code:

                coupon, discount_amount, coupon_error = validate_cp_coupon(
                    coupon_code=coupon_code,
                    services_subtotal=service_total,
                    selected_services=selected_services,
                    delivery_type=delivery_type
                )

                if not coupon_error and coupon:

                    validated_coupon = coupon

                    existing_customer = Customer_db.objects.filter(
                        store=store,
                        phone=phone
                    ).first()

                    customer_error = validate_coupon_customer(
                        coupon,
                        existing_customer
                    )

                    if customer_error:
                        coupon_error = customer_error

            if coupon_error:
                return JsonResponse({
                    'valid': False,
                    'errors': [coupon_error]
                }, status=400)

            return JsonResponse({
                'valid': True,
                'message': 'Validation successful.',
                'coupon_code': (
                    validated_coupon.code
                    if validated_coupon else ''
                ),
                'discount_amount': str(discount_amount),
            })

        # =========================================
        # FINAL COUPON VALIDATION
        # =========================================

        coupon = None
        discount_amount = Decimal('0.00')

        if coupon_code:

            coupon, discount_amount, coupon_error = validate_cp_coupon(
                coupon_code=coupon_code,
                services_subtotal=service_total,
                selected_services=selected_services,
                delivery_type=delivery_type
            )

            if not coupon_error and coupon:

                existing_customer = Customer_db.objects.filter(
                    store=store,
                    phone=phone
                ).first()

                coupon_error = validate_coupon_customer(
                    coupon,
                    existing_customer
                )

            if coupon_error:

                messages.error(request, coupon_error)

                return render(
                    request,
                    'store/store_order_form.html',
                    {
                        'services': services,
                        'categories': categories,
                        'coupons': coupons,
                        'form_data': request.POST,
                        'selected_service_ids': service_ids,
                        'scanner_label': scanner_label_post,
                        'razorpay_key': settings.RAZORPAY_KEY_ID,
                    }
                )

        # =========================================
        # CREATE / UPDATE CUSTOMER
        # =========================================

        customer, created = Customer_db.objects.get_or_create(
            store=store,
            phone=phone,
            defaults={
                'customer_name': customer_name,
                'email': email,
                'address': address
            }
        )

        log_activity(
            actor_name=store.store_name,
            action="CREATE" if created else "UPDATE",
            module="Customers",
            source="Store",
            comment=(
                f"Customer {customer.customer_name} "
                f"({'created' if created else 'details updated'}) "
                f"while creating a new order."
            )
        )

        if not created:

            customer.customer_name = customer_name

            if email:
                customer.email = email

            if address:
                customer.address = address

            customer.save()

        # =========================================
        # APPLY COUPON DISCOUNT
        # =========================================

        discounted_subtotal = max(
            Decimal('0.00'),
            service_total - discount_amount
        )

        base_total = discounted_subtotal + delivery_charge

        # =========================================
        # GATEWAY FEE CALCULATION
        # =========================================

        if apply_fee:

            gw_fee, gw_gst, total_amount = calculate_gateway_fee(
                base_total
            )

            fee_note = (
                f'Services: ₹{service_total} | '
                f'Coupon: {coupon.code if coupon else "None"} | '
                f'Discount: ₹{discount_amount} | '
                f'Delivery: ₹{delivery_charge} | '
                f'Gateway Fee (2%): ₹{gw_fee} | '
                f'GST on Fee (18%): ₹{gw_gst} | '
                f'Payment: UPI/Razorpay'
            )

        else:

            gw_fee = Decimal('0.00')
            gw_gst = Decimal('0.00')
            total_amount = base_total

            fee_note = (
                f'Services: ₹{service_total} | '
                f'Coupon: {coupon.code if coupon else "None"} | '
                f'Discount: ₹{discount_amount} | '
                f'Delivery: ₹{delivery_charge} | '
                f'Payment: Cash (no gateway fee)'
            )

        # =========================================
        # PAYMENT STATUS
        # =========================================

        if payment_done:
            payment_status = (
                'Paid'
                if payment_type_val == 'full'
                else 'Advance'
            )
        else:
            payment_status = 'Pending'

        # =========================================
        # COMMISSION CALCULATION
        # =========================================

        commission_percentage = Decimal(
            str(store.commission_percentage or 0)
        )

        commission_amount = (
            total_amount
            * commission_percentage
            / Decimal('100')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )

        # =========================================
        # CREATE ORDER
        # =========================================

        order = ServiceOrder_db.objects.create(

            store=store,
            customer=customer,

            coupon=coupon,
            subtotal_amount=service_total,
            discount_amount=discount_amount,

            product_type=product_type,
            product_brand=product_brand,
            product_model=product_model,
            product_color=product_color,
            product_condition=product_condition,

            service=selected_services.first(),

            special_instructions=special_instructions,

            total_amount=total_amount,

            advance_amount=(
                advance_amount
                if payment_status == 'Advance'
                else Decimal('0.00')
            ),

            paid_amount=(
                total_amount
                if payment_done and payment_type_val == 'full'
                else advance_amount
                if payment_done and payment_type_val == 'advance'
                else Decimal('0.00')
            ),

            notes=fee_note,

            pickup_date=pickup_date,
            delivery_date=delivery_date,

            delivery_type=delivery_type,
            delivery_city=delivery_city,
            delivery_pincode=delivery_pincode,
            delivery_address=delivery_address,
            delivery_charge=delivery_charge,

            commission_percentage_snapshot=commission_percentage,
            commission_amount=commission_amount,

            gateway_fee=gw_fee,
            gateway_gst=gw_gst,

            payment_status=payment_status,
            order_status='Pending',
            order_type='store',

            scanner_label_used=scanner_label_post or None,
        )

        # =========================================
        # SAVE COUPON USAGE
        # =========================================

        if coupon:

            CouponUsage_db.objects.create(
                coupon=coupon,
                customer=customer,
                order=order,
                discount_amount=discount_amount
            )

        # =========================================
        # SAVE ORDER SERVICES
        # =========================================

        for svc in selected_services:

            ServiceOrderItem_db.objects.create(
                order=order,
                service=svc,
                price=svc.service_price
            )

        # =========================================
        # SAVE UPLOADED MEDIA
        # =========================================

        for f in uploaded_files:

            media_type = (
                'photo'
                if f.content_type in allowed_image_types
                else 'video'
            )

            ServiceOrderMedia_db.objects.create(
                order=order,
                file=f,
                media_type=media_type
            )

        # =========================================
        # SCANNER ASSIGNMENT
        # =========================================

        if scanner_label_post:

            try:

                sc = Scanner_db.objects.get(
                    scanner_label=scanner_label_post
                )

                sc.current_order = order
                sc.status = 'in_use'
                sc.save()

                log_activity(
                    actor_name=store.store_name,
                    action="UPDATE",
                    module="Scanner",
                    source="Store",
                    comment=(
                        f"Scanner {sc.scanner_label} assigned to "
                        f"order #{order.order_id}."
                    )
                )

                order.scanner = sc
                order.scanner_code_used = sc.scanner_code

                order.save(
                    update_fields=[
                        'scanner',
                        'scanner_code_used'
                    ]
                )

            except Scanner_db.DoesNotExist:
                pass

        # =========================================
        # PAYMENT TRANSACTION
        # =========================================

        if payment_done and payment_status != 'Pending':

            txn_amount = (
                total_amount
                if payment_type_val == 'full'
                else advance_amount
            )

            PaymentTransaction_db.objects.create(
                order=order,
                transaction_no=1,
                payment_type=payment_type_val,
                payment_method=(
                    payment_method
                    if payment_method != 'pending'
                    else 'cash'
                ),
                amount=txn_amount,
                razorpay_payment_id=rz_payment_id,
                razorpay_order_id=rz_order_id_post,
                paid_by=store.store_name,
            )

            log_activity(
                actor_name=store.store_name,
                action="CREATE",
                module="Payments",
                source="Store",
                comment=(
                    f"{payment_type_val.title()} payment recorded for "
                    f"new order #{order.order_id}. "
                    f"Method: {payment_method}. Amount: ₹{txn_amount}."
                )
            )

        # =========================================
        # ORDER STATUS LOG
        # =========================================

        service_names = ', '.join(
            svc.get_service_name_display()
            for svc in selected_services
        )

        OrderStatusLog_db.objects.create(
            order=order,
            order_status='Order Placed',
            payment_status=payment_status,
            note=f'Services: {service_names}.',
            updated_by=request.session.get(
                'store_name',
                'Store'
            ),
        )

        log_activity(
            actor_name=request.session.get(
                'store_name',
                'Store'
            ),
            action="CREATE",
            module="Orders",
            source="Store",
            comment=(
                f"New order #{order.order_id} created by Store. "
                f"Customer: {customer.customer_name}. "
                f"Total: ₹{order.total_amount}."
            )
        )

        return redirect(
            'store_order_detail',
            order_id=order.order_id
        )

    # =========================================
    # GET REQUEST
    # =========================================

    return render(
        request,
        'store/store_order_form.html',
        {
            'services': services,
            'categories': categories,
            'coupons': coupons,
            'selected_service_ids': [],
            'scanner_label': scanner_label,
            'razorpay_key': settings.RAZORPAY_KEY_ID,
        }
    )

# ─────────────────────────────────────────────
# EDIT ORDER
# ─────────────────────────────────────────────
@store_login_required
def store_edit_order(request, order_id):
    store_id = request.session.get('store_id')

    try:
        store = Store_db.objects.get(id=store_id)
    except Store_db.DoesNotExist:
        request.session.flush()
        return redirect('store_login')

    try:
        order = (
            ServiceOrder_db.objects
            .select_related(
                'customer', 'service', 'service__category'
            )
            .prefetch_related(
                'items__service', 'media'
            )
            .get(
                order_id=order_id,
                store=store,
                order_type='store',
            )
        )
    except ServiceOrder_db.DoesNotExist:
        messages.error(
            request,
            'Only Store-created orders can be edited.'
        )
        return redirect('store_orders')
    services   = Service_db.objects.filter(status=True).select_related('category')
    categories = Category_db.objects.filter(status='active').order_by('category_name')
    current_service_ids = list(order.items.values_list('service_id', flat=True))
    if not current_service_ids and order.service_id:
        current_service_ids = [order.service_id]

    if request.method == 'POST':
        customer_name = request.POST.get('customer_name', '').strip()
        phone         = request.POST.get('phone', '').strip()
        email         = request.POST.get('email', '').strip() or None
        address       = request.POST.get('address', '').strip() or None

        product_type      = request.POST.get('product_type', '').strip()
        product_brand     = request.POST.get('product_brand', '').strip() or None
        product_model     = request.POST.get('product_model', '').strip() or None
        product_color     = request.POST.get('product_color', '').strip() or None
        product_condition = request.POST.get('product_condition', '').strip() or None
        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None
        pickup_date   = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None
        delivery_type    = request.POST.get('delivery_type', 'store')
        delivery_city    = request.POST.get('delivery_city', '').strip() or None
        delivery_pincode = request.POST.get('delivery_pincode', '').strip() or None
        delivery_address = request.POST.get('delivery_address', '').strip() or None

        try:
            delivery_charge = round(float(
                request.POST.get('delivery_charge', '0') or '0'
            ), 2)
        except ValueError:
            delivery_charge = 0.00

        payment_action = request.POST.get('payment_action', '')
        try:
            new_advance_amount = round(float(
                request.POST.get('new_advance_amount', '0') or '0'
            ), 2)
        except ValueError:
            new_advance_amount = 0.0

        uploaded_files   = request.FILES.getlist('product_media')
        delete_media_ids = request.POST.getlist('delete_media')

        errors = []

        if not customer_name:
            errors.append('Customer name is required.')
        if not phone or len(phone) != 10 or not phone.isdigit():
            errors.append('A valid 10-digit phone number is required.')
        if email:
            import re
            if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
                errors.append('Please enter a valid email address.')
        if not product_type:
            errors.append('Product category is required.')
        if not service_ids:
            errors.append('Please select at least one service.')
        if not delivery_city:
            errors.append('City is required.')
        if delivery_pincode and (not delivery_pincode.isdigit() or len(delivery_pincode) != 6):
            errors.append('Pincode must be exactly 6 digits.')
        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')

        allowed_image_types = ['image/jpeg', 'image/png', 'image/webp']
        allowed_video_types = ['video/mp4', 'video/quicktime', 'video/x-msvideo']

        for f in uploaded_files:
            if f.content_type in allowed_image_types:
                if f.size > 10 * 1024 * 1024:
                    errors.append(f'Image "{f.name}" exceeds the 10 MB limit.')
            elif f.content_type in allowed_video_types:
                if f.size > 25 * 1024 * 1024:
                    errors.append(f'Video "{f.name}" exceeds the 25 MB limit.')
            else:
                errors.append(f'"{f.name}" is not a supported file type.')

        if errors:
            for err in errors:
                messages.error(request, err)
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': [int(i) for i in service_ids],
                'razorpay_key':         settings.RAZORPAY_KEY_ID,
            })

        selected_services = Service_db.objects.filter(id__in=service_ids)
        if not selected_services.exists():
            messages.error(request, 'Selected services are invalid.')
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': current_service_ids,
                'razorpay_key':         settings.RAZORPAY_KEY_ID,
            })

        customer = order.customer
        if customer.phone != phone:
            existing = Customer_db.objects.filter(
                store=store, phone=phone
            ).exclude(id=customer.id).first()
            if existing:
                order.customer = existing
                customer       = existing
            else:
                customer.phone = phone

        customer.customer_name = customer_name
        if email:   customer.email   = email
        if address: customer.address = address
        customer.save()

        service_total = sum(Decimal(str(s.service_price)) for s in selected_services)
        total_amount  = service_total + Decimal(str(delivery_charge))

        order.customer             = customer
        order.product_type         = product_type
        order.product_brand        = product_brand
        order.product_model        = product_model
        order.product_color        = product_color
        order.product_condition    = product_condition
        order.service              = selected_services.first()
        order.special_instructions = special_instructions
        order.total_amount         = total_amount
        order.pickup_date          = pickup_date
        order.delivery_date        = delivery_date
        order.delivery_type        = delivery_type
        order.delivery_city        = delivery_city
        order.delivery_pincode     = delivery_pincode
        order.delivery_address     = delivery_address
        order.delivery_charge      = Decimal(str(delivery_charge))

        # ✅ If admin had verified this order, reset to Pending since details changed
        was_verified = order.order_status == 'verified'
        if was_verified:
            order.order_status = 'Pending'

        order.save(update_fields=[
            'customer', 'product_type', 'product_brand', 'product_model',
            'product_color', 'product_condition', 'service', 'special_instructions',
            'total_amount', 'pickup_date', 'delivery_date', 'delivery_type',
            'delivery_city', 'delivery_pincode', 'delivery_address', 'delivery_charge',
            'order_status',
        ])

        already_paid_sum = (
            PaymentTransaction_db.objects.filter(order=order)
            .aggregate(t=Sum('amount'))['t'] or Decimal('0')
        )

        if order.payment_status == 'Paid' and already_paid_sum < total_amount:
            order.payment_status = 'Advance'
            order.advance_amount = already_paid_sum
            order.save(update_fields=['payment_status', 'advance_amount'])
            messages.warning(
                request,
                f'Order total increased to ₹{total_amount:.2f}. '
                f'₹{already_paid_sum:.2f} already collected — status changed to Advance. '
                f'Balance due: ₹{(total_amount - already_paid_sum):.2f}.'
            )

        rz_payment_id_post = request.POST.get('razorpay_payment_id', '').strip()
        upi_already_logged = bool(rz_payment_id_post)

        if payment_action == 'full':
            already_full = PaymentTransaction_db.objects.filter(
                order=order, payment_type='full'
            ).exists()
            if not already_full:
                already_paid_sum = (
                    PaymentTransaction_db.objects.filter(order=order)
                    .aggregate(t=Sum('amount'))['t'] or Decimal('0')
                )
                balance_due = max(total_amount - already_paid_sum, Decimal('0'))
                txn_amount  = balance_due if balance_due > 0 else total_amount

                order.payment_status = 'Paid'
                order.advance_amount = total_amount
                order.save(update_fields=['payment_status', 'advance_amount'])

                if not upi_already_logged:
                    txn_count = PaymentTransaction_db.objects.filter(order=order).count()
                    PaymentTransaction_db.objects.create(
                        order          = order,
                        transaction_no = txn_count + 1,
                        payment_type   = 'full',
                        payment_method = 'cash',
                        amount         = txn_amount,
                        paid_by        = store.store_name,
                    )
                    
                    log_activity(
                        actor_name=store.store_name,
                        action="CREATE",
                        module="Payments",
                        source="Store",
                        comment=(
                            f"Full cash payment recorded while editing "
                            f"order #{order.order_id}. Amount: ₹{txn_amount}."
                        )
                    )

            else:
                messages.info(
                    request,
                    f'Order {order.order_id} is already fully paid — '
                    f'no duplicate transaction logged.'
                )

        elif payment_action == 'advance' and new_advance_amount > 0:
            order.advance_amount = Decimal(str(new_advance_amount))
            order.payment_status = 'Advance'
            order.save(update_fields=['payment_status', 'advance_amount'])

            if not upi_already_logged:
                txn_count = PaymentTransaction_db.objects.filter(order=order).count()
                PaymentTransaction_db.objects.create(
                    order          = order,
                    transaction_no = txn_count + 1,
                    payment_type   = 'advance',
                    payment_method = 'cash',
                    amount         = Decimal(str(new_advance_amount)),
                    paid_by        = store.store_name,
                )
                
                
                log_activity(
                    actor_name=store.store_name,
                    action="CREATE",
                    module="Payments",
                    source="Store",
                    comment=(
                        f"Advance cash payment recorded while editing "
                        f"order #{order.order_id}. "
                        f"Amount: ₹{new_advance_amount}."
                    )
                )


            messages.success(
                request,
                f'Advance of ₹{new_advance_amount} recorded for order {order.order_id}.'
            )

        order.items.all().delete()
        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price,
            )

        if delete_media_ids:
            media_to_delete = ServiceOrderMedia_db.objects.filter(
                id__in=delete_media_ids, order=order
            )
            for media in media_to_delete:
                if media.file:
                    import os
                    if os.path.isfile(media.file.path):
                        os.remove(media.file.path)
            media_to_delete.delete()

        for f in uploaded_files:
            media_type = 'photo' if f.content_type in allowed_image_types else 'video'
            ServiceOrderMedia_db.objects.create(
                order=order, file=f, media_type=media_type,
            )

        change_parts  = []
        service_names = ', '.join(
            svc.get_service_name_display() for svc in selected_services
        )
        

        if delete_media_ids or uploaded_files:
            media_parts = []
            if delete_media_ids:
                media_parts.append(f'{len(delete_media_ids)} file(s) removed')
            if uploaded_files:
                media_parts.append(f'{len(uploaded_files)} file(s) added')
            change_parts.append('Media: ' + ', '.join(media_parts))

        if payment_action == 'full':
            change_parts.append(f'Payment: fully paid (₹{total_amount:.2f})')
        elif payment_action == 'advance' and new_advance_amount > 0:
            change_parts.append(f'Payment: advance recorded (₹{new_advance_amount:.2f})')

        

        edit_note = ' | '.join(change_parts)

        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = 'Order Edited',
            payment_status = order.payment_status,
            note           = edit_note,
            updated_by     = request.session.get('store_name', 'Store'),
        )
        log_activity(
            actor_name=request.session.get('store_name', 'Store'),
            action="UPDATE",
            module="Orders",
            source="Store",
            comment=f"Order #{order.order_id} edited by Store. Changes: {edit_note}"
        )

        return redirect('store_order_detail', order_id=order.order_id)

    return render(request, 'store/store_edit_order.html', {
        'order':                order,
        'services':             services,
        'categories':           categories,
        'selected_service_ids': current_service_ids,
        'razorpay_key':         settings.RAZORPAY_KEY_ID,
    })


# ─────────────────────────────────────────────
# PROFILE
# ─────────────────────────────────────────────
@store_login_required
def store_profile(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    if request.method == 'POST':
        form_type = request.POST.get('form_type')

        if form_type == 'store_update':
            store_name = request.POST.get('store_name', '').strip()
            location   = request.POST.get('location', '').strip()
            address    = request.POST.get('address', '').strip()
            pincode    = request.POST.get('pincode', '').strip() or None

            if not store_name or not location:
                messages.error(request, 'Store name and location are required.')
            else:
                store.store_name = store_name
                store.location   = location
                store.address    = address or None
                store.pincode    = pincode
                store.save()
                request.session['store_name'] = store.store_name

        elif form_type == 'operator_update':
            operator_name = request.POST.get('operator_name', '').strip()
            phone         = request.POST.get('phone', '').strip()
            email         = request.POST.get('email', '').strip()

            if not operator_name or not phone or not email:
                messages.error(request, 'All owner fields are required.')
            elif len(phone) != 10 or not phone.isdigit():
                messages.error(request, 'Enter a valid 10-digit phone number.')
            else:
                if Store_db.objects.filter(owner_email=email).exclude(id=store.id).exists():
                    messages.error(request, 'This email is already in use by another store.')
                else:
                    store.owner_full_name = operator_name
                    store.owner_phone     = phone
                    store.owner_email     = email
                    store.save()
                    request.session['owner_name'] = store.owner_full_name

        elif form_type == 'password_update':
            current_password = request.POST.get('current_password', '')
            new_password     = request.POST.get('new_password', '')
            confirm_password = request.POST.get('confirm_password', '')

            if store.password != current_password:
                messages.error(request, 'Current password is incorrect.')
            elif len(new_password) < 6:
                messages.error(request, 'New password must be at least 6 characters.')
            elif new_password != confirm_password:
                messages.error(request, 'New passwords do not match.')
            else:
                store.password = new_password
                store.save()

        return redirect('store_profile')

    return render(request, 'store/store_profile.html', {'store': store})


@store_login_required
def reset_scanner(request, order_id):
    if request.method != 'POST':
        return redirect('store_order_detail', order_id=order_id)

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    order    = ServiceOrder_db.objects.get(order_id=order_id, store=store, order_type='store')

    if order.scanner:
        order.scanner.reset()
        order.scanner = None
        order.save()
        messages.success(request, 'Scanner tag released and available for reuse.')
    else:
        messages.warning(request, 'No active scanner tag linked to this order.')

    return redirect('store_order_detail', order_id=order_id)


# ─────────────────────────────────────────────
# CP ORDERS
# ─────────────────────────────────────────────
@store_login_required
def store_cp_orders(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get('status', 'all')
    query         = request.GET.get('q', '').strip()
    from_date     = request.GET.get('from_date', '')
    to_date       = request.GET.get('to_date', '')
    cp_id         = request.GET.get('cp', '').strip()

    orders = (
        ServiceOrder_db.objects
        .filter(store=store, collection_point__isnull=False)
        .select_related('customer', 'service', 'collection_point')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

    if active_status != 'all':
        orders = orders.filter(order_status=active_status)
    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query)
        )
    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)
    if cp_id:
        orders = orders.filter(collection_point__id=cp_id)

    base_qs = ServiceOrder_db.objects.filter(
        store=store, collection_point__isnull=False
    )

    # Exclude refunded/cancelled from revenue
    total_revenue = (
        base_qs
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(total=Sum('total_amount'))['total'] or 0
    )

    total_orders    = base_qs.count()
    pending_count   = base_qs.filter(order_status='Pending').count()
    delivered_count = base_qs.filter(order_status='Delivered').count()

    collection_points = CollectionPoint_db.objects.filter(store=store, is_active=True)

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'store/store_cp_orders.html', {
        'orders':            orders,
        'active_status':     active_status,
        'query':             query,
        'from_date':         from_date,
        'to_date':           to_date,
        'cp_id':             cp_id,
        'total_revenue':     total_revenue,
        'total_orders':      total_orders,
        'pending_count':     pending_count,
        'delivered_count':   delivered_count,
        'collection_points': collection_points,
    })


# ─────────────────────────────────────────────
# REVIEWS
# ─────────────────────────────────────────────
@store_login_required
def store_reviews(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    tab           = request.GET.get('tab', 'active')
    search        = request.GET.get('search', '').strip()
    rating_filter = request.GET.get('rating', '').strip()

    base_qs = ServiceOrderReview_db.objects.filter(
        order__store=store
    ).select_related('customer', 'order', 'order_item__service')

    if tab == 'hidden':
        qs = base_qs.filter(status='hidden')
    else:
        tab = 'active'
        qs  = base_qs.filter(status='active')

    if search:
        qs = qs.filter(
            Q(customer__customer_name__icontains=search) |
            Q(order__order_id__icontains=search)         |
            Q(order__product_type__icontains=search)     |
            Q(review_text__icontains=search)
        )

    if rating_filter == '3below':
        qs = qs.filter(rating__lte=3)
    elif rating_filter and rating_filter.isdigit():
        qs = qs.filter(rating=int(rating_filter))

    qs = qs.order_by('-created_at')

    all_qs          = base_qs
    total_reviews   = all_qs.count()
    avg_rating      = round(all_qs.aggregate(a=Avg('rating'))['a'] or 0, 1)
    five_star       = all_qs.filter(rating=5).count()
    hidden_count    = all_qs.filter(status='hidden').count()
    published_count = all_qs.filter(status='active').count()

    star5 = all_qs.filter(rating=5).count()
    star4 = all_qs.filter(rating=4).count()
    star3 = all_qs.filter(rating=3).count()
    star2 = all_qs.filter(rating=2).count()
    star1 = all_qs.filter(rating=1).count()

    paginator = Paginator(qs, 15)
    page_obj  = paginator.get_page(request.GET.get('page'))

    return render(request, 'store/store_reviews.html', {
        'reviews':         page_obj,
        'page_obj':        page_obj,
        'tab':             tab,
        'search':          search,
        'rating_filter':   rating_filter,
        'total_reviews':   total_reviews,
        'avg_rating':      avg_rating,
        'five_star':       five_star,
        'hidden_count':    hidden_count,
        'published_count': published_count,
        'star5': star5,
        'star4': star4,
        'star3': star3,
        'star2': star2,
        'star1': star1,
    })


@store_login_required
def store_review_detail(request, review_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    review = get_object_or_404(
        ServiceOrderReview_db.objects.select_related(
            'customer', 'order', 'order_item__service',
            'order_item__service__category'
        ),
        id=review_id,
        order__store=store
    )

    other_reviews = ServiceOrderReview_db.objects.filter(
        customer=review.customer,
        order__store=store,
    ).exclude(id=review.id).select_related(
        'order', 'order_item__service'
    ).order_by('-created_at')

    all_orders = ServiceOrder_db.objects.filter(
        customer=review.customer,
        store=store,
    ).order_by('-created_at')

    return render(request, 'store/store_review_detail.html', {
        'review':        review,
        'other_reviews': other_reviews,
        'all_orders':    all_orders,
    })


# ─────────────────────────────────────────────
# SERVICE REPORT
# ─────────────────────────────────────────────
@store_login_required
def store_service_report(request):
    store_id = request.session.get('store_id')
    store    = get_object_or_404(Store_db, id=store_id)

    sort_by         = request.GET.get('sort_by',    'revenue').strip()
    search          = request.GET.get('search',     '').strip()
    category_filter = request.GET.get('category',   '').strip()
    start_date      = request.GET.get('start_date', '').strip()
    end_date        = request.GET.get('end_date',   '').strip()

    # Exclude refunded/cancelled orders from service report
    items_qs = ServiceOrderItem_db.objects.filter(
        order__store=store,
        service__isnull=False,
    ).exclude(
        order__payment_status='Refunded'
    ).exclude(
        order__order_status='Cancelled'
    )

    if start_date:
        items_qs = items_qs.filter(order__created_at__date__gte=start_date)
    if end_date:
        items_qs = items_qs.filter(order__created_at__date__lte=end_date)
    if category_filter:
        items_qs = items_qs.filter(service__category__id=category_filter)
    if search:
        items_qs = items_qs.filter(
            Q(service__service_name__icontains=search) |
            Q(service__category__category_name__icontains=search)
        )

    services_qs = (
        items_qs
        .values(
            'service__id',
            'service__service_name',
            'service__category__category_name',
        )
        .annotate(
            total_orders  = Count('order', distinct=True),
            total_qty     = Count('id'),
            total_revenue = Sum('price'),
            avg_price     = Avg('price'),
        )
    )

    sort_map = {
        'revenue':   '-total_revenue',
        'orders':    '-total_orders',
        'avg_price': '-avg_price',
    }
    services_qs = services_qs.order_by(sort_map.get(sort_by, '-total_revenue'))
    services    = list(services_qs)

    max_rev = max((s['total_revenue'] or 0 for s in services), default=1)
    for s in services:
        rev = s['total_revenue'] or Decimal('0')
        s['revenue_pct'] = float(rev / max_rev * 100) if max_rev else 0

    total_revenue           = sum(s['total_revenue'] or 0 for s in services)
    total_orders            = sum(s['total_orders'] for s in services)
    num_services            = len(services)
    avg_revenue_per_service = (total_revenue / num_services) if num_services else Decimal('0')

    top = services[0] if services else None
    top_service_name    = top['service__service_name'].capitalize() if top else '—'
    top_service_revenue = (top['total_revenue'] or 0) if top else 0

    kpis = {
        'total_revenue':           total_revenue,
        'total_orders':            total_orders,
        'avg_revenue_per_service': avg_revenue_per_service,
        'top_service_name':        top_service_name,
        'top_service_revenue':     top_service_revenue,
    }

    categories = Category_db.objects.filter(status='active').order_by('category_name')

    return render(request, 'store/store_service_report.html', {
        'services':        services,
        'kpis':            kpis,
        'categories':      categories,
        'sort_by':         sort_by,
        'search':          search,
        'category_filter': category_filter,
        'start_date':      start_date,
        'end_date':        end_date,
    })





@store_login_required
def store_payouts(request):

    store_id = request.session.get('store_id')
    store = get_object_or_404(Store_db, id=store_id)

    today = timezone.localdate()

    first_order = ServiceOrder_db.objects.filter(
        store=store,
        commission_amount__gt=0
    ).order_by('created_at').first()

    monthly_payouts = []

    if first_order:
        start_year = first_order.created_at.year
        start_month = first_order.created_at.month

        year = today.year
        month = today.month

        while (year, month) >= (start_year, start_month):

            month_orders = ServiceOrder_db.objects.filter(
                store=store,
                commission_amount__gt=0,
                created_at__year=year,
                created_at__month=month
            )

            totals = month_orders.aggregate(
                total_orders=Count('id'),
                total_order_amount=Sum('total_amount'),
                total_commission=Sum('commission_amount')
            )

            monthly_commission = (
                totals['total_commission'] or Decimal('0.00')
            )

            if monthly_commission > 0:

                payout = MonthlyPayout_db.objects.filter(
                    store=store,
                    year=year,
                    month=month
                ).first()

                last_day = calendar.monthrange(year, month)[1]

                monthly_payouts.append({
                    'year': year,
                    'month': month,
                    'month_label': date(year, month, 1).strftime('%B %Y'),
                    'start_date': date(year, month, 1),
                    'end_date': date(year, month, last_day),
                    'total_orders': totals['total_orders'] or 0,
                    'total_order_amount': (
                        totals['total_order_amount'] or Decimal('0.00')
                    ),
                    'total_commission': monthly_commission,
                    'status': 'RELEASED' if payout else 'NOT RELEASED',
                })

            if month == 1:
                month = 12
                year -= 1
            else:
                month -= 1

    # Calculate total commission from all monthly payout records
    total_commission = sum(
        (
            payout['total_commission']
            for payout in monthly_payouts
        ),
        Decimal('0.00')
    )

    context = {
        'store': store,
        'monthly_payouts': monthly_payouts,
        'total_commission': total_commission,
    }

    return render(request, 'store/store_payouts.html', context)

@store_login_required
def store_payout_details(request, year, month):

    store_id = request.session.get('store_id')
    store = get_object_or_404(Store_db, id=store_id)

    if month < 1 or month > 12:
        return redirect('store_payouts')

    last_day = calendar.monthrange(year, month)[1]

    orders = ServiceOrder_db.objects.filter(
        store=store,
        commission_amount__gt=0,
        created_at__year=year,
        created_at__month=month
    ).select_related(
        'customer',
        'collection_point'
    ).order_by('-created_at')

    totals = orders.aggregate(
        total_orders=Count('id'),
        total_order_amount=Sum('total_amount'),
        total_commission=Sum('commission_amount')
    )

    payout = MonthlyPayout_db.objects.filter(
        store=store,
        year=year,
        month=month
    ).first()

    context = {
        'store': store,
        'orders': orders,
        'year': year,
        'month': month,
        'month_label': date(year, month, 1).strftime('%B %Y'),
        'start_date': date(year, month, 1),
        'end_date': date(year, month, last_day),
        'total_orders': totals['total_orders'] or 0,
        'total_order_amount': totals['total_order_amount'] or Decimal('0.00'),
        'total_commission': totals['total_commission'] or Decimal('0.00'),
        'payout': payout,
        'is_released': bool(payout),
    }

    return render(request, 'store/store_payout_details.html', context)
