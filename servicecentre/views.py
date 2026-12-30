from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Sum, Count, Q, Avg, DecimalField as DF
from django.db.models.functions import Coalesce, TruncDay
from django.utils import timezone
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import JsonResponse, HttpResponse , Http404
from urllib.parse import urlparse, parse_qs
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import json, csv
import uuid
from app.models import *
from app.utils import log_activity
from django.db import transaction
from django.views.decorators.http import require_POST
from django.urls import reverse
from urllib.parse import quote
from django.core.files.storage import default_storage
from urllib.parse import urlencode
from django.db.models.deletion import ProtectedError


# ─── Helpers ──────────────────────────────────────────────────────────────────

def sc_login_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.session.get('sc_logged_in'):
            return redirect('sc_login')
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


def get_sc(request):
    sc_id = request.session.get('sc_id')
    return ServiceCentre_db.objects.filter(id=sc_id).first()


def _sc_stores(sc):
    return Store_db.objects.filter(service_centre=sc)


def _sc_collection_points(sc):
    stores = _sc_stores(sc)
    return (
        CollectionPoint_db.objects.filter(service_centre=sc) |
        CollectionPoint_db.objects.filter(store__in=stores)
    ).distinct()


def _sc_orders(sc):
    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)
    return ServiceOrder_db.objects.filter(
        Q(store__in=stores) | Q(collection_point__in=cps)
    ).distinct()


def _revenue(qs):
    """Return revenue excluding refunded and cancelled orders."""
    return (
        qs
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(s=Sum('total_amount'))['s'] or 0
    )


CHART_COLORS = [
    '#4dc9f6', '#f67019', '#f53794', '#537bc4',
    '#acc236', '#166a8f', '#00a950', '#8549ba',
]


from django.db.models import Q



def service_centre_notifications(request):

    # Check Service Centre login
    if not request.session.get('sc_logged_in'):
        return {
            'latest_orders': []
        }

    sc_id = request.session.get('sc_id')

    sc = ServiceCentre_db.objects.filter(
        id=sc_id
    ).first()

    if not sc:
        return {
            'latest_orders': []
        }

    # Same relationship used in views.py
    stores = Store_db.objects.filter(
        service_centre=sc
    )

    cps = (
        CollectionPoint_db.objects.filter(
            service_centre=sc
        )
        |
        CollectionPoint_db.objects.filter(
            store__in=stores
        )
    ).distinct()

    # Fetch latest 5 orders belonging to this Service Centre
    latest_orders = (
        ServiceOrder_db.objects
        .filter(
            Q(store__in=stores) |
            Q(collection_point__in=cps)
        )
        .select_related(
            'customer',
            'store',
            'collection_point'
        )
        .order_by('-created_at')[:5]
    )

    return {
        'latest_orders': latest_orders
    }

# ─── Login / Logout ───────────────────────────────────────────────────────────
def sc_login(request):
    if request.session.get('sc_logged_in'):
        return redirect('sc_home')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        try:
            sc = ServiceCentre_db.objects.get(
                username=username,
                is_active=True
            )
        except ServiceCentre_db.DoesNotExist:
            return render(
                request,
                'servicecentre/sc_login.html',
                {'error': True}
            )

        if sc.password != password:
            return render(
                request,
                'servicecentre/sc_login.html',
                {'error': True}
            )

        if sc.status != 'active':
            return render(
                request,
                'servicecentre/sc_login.html',
                {'inactive': True}
            )

        # Login session
        request.session['sc_logged_in'] = True
        request.session['sc_id'] = sc.id
        request.session['sc_name'] = (
            sc.service_centre_name or sc.service_centre_code
        )
        request.session['sc_username'] = sc.username

        # Activity Log
        log_activity(
            actor_name=sc.service_centre_name or sc.username,
            action='LOGIN',
            module='Service Centre',
            source="SC",
            comment=f"Service Centre '{sc.service_centre_name or sc.service_centre_code}' logged in successfully."
        )

        return redirect('sc_home')

    return render(request, 'servicecentre/sc_login.html')


def sc_logout(request):
    # Get Service Centre details before clearing the session
    sc_name = request.session.get('sc_name', 'Service Centre')
    sc_username = request.session.get('sc_username', '')

    # Activity Log
    if request.session.get('sc_logged_in'):
        log_activity(
            actor_name=sc_name or sc_username,
            action='LOGOUT',
            module='Service Centre',
            source="SC",
            comment=f"Service Centre '{sc_name}' logged out successfully."
        )

    # Clear session
    for key in [
        'sc_logged_in',
        'sc_id',
        'sc_name',
        'sc_username'
    ]:
        request.session.pop(key, None)

    return redirect('sc_login')


# ─── Home ─────────────────────────────────────────────────────────────────────

@sc_login_required
def sc_home(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)
    orders = _sc_orders(sc)

    total_orders           = orders.count()
    total_earnings         = _revenue(orders)
    completed_orders_count = orders.filter(order_status='Delivered').count()
    total_customers_count  = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps)
    ).distinct().count()

    total_store_orders = orders.filter(collection_point__isnull=True).count()
    total_cp_orders    = orders.filter(collection_point__isnull=False).count()

    this_week_start = timezone.now() - timedelta(days=7)
    last_week_start = timezone.now() - timedelta(days=14)
    week_ago        = timezone.now() - timedelta(days=7)

    new_orders_count = orders.filter(order_status='Pending').count()
    new_store_orders = orders.filter(collection_point__isnull=True, created_at__gte=week_ago).count()
    new_cp_orders    = orders.filter(collection_point__isnull=False, created_at__gte=week_ago).count()

    this_week_earn = _revenue(orders.filter(created_at__gte=this_week_start))
    last_week_earn = _revenue(orders.filter(
        created_at__gte=last_week_start,
        created_at__lt=this_week_start
    ))

    earning_growth = (
        round(((this_week_earn - last_week_earn) / last_week_earn) * 100, 1)
        if last_week_earn and last_week_earn > 0 else 0
    )

    new_cust_this = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps),
        created_at__gte=this_week_start
    ).distinct().count()

    new_cust_last = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps),
        created_at__gte=last_week_start,
        created_at__lt=this_week_start
    ).distinct().count()

    customer_growth = (
        round(((new_cust_this - new_cust_last) / new_cust_last) * 100, 1)
        if new_cust_last and new_cust_last > 0 else 0
    )

    # ✅ Include verified in all status counts
    pending_count    = orders.filter(order_status='Pending').count()
    verified_count   = orders.filter(order_status='verified').count()
    processing_count = orders.filter(order_status='Processing').count()
    delivered_count  = orders.filter(order_status='Delivered').count()
    cancelled_count  = orders.filter(order_status='Cancelled').count()

    def pct(n):
        return round(n / total_orders * 100, 1) if total_orders else 0

    order_status_percent = {
        'pending':    pct(pending_count),
        'verified':   pct(verified_count),
        'processing': pct(processing_count),
        'delivered':  pct(delivered_count),
        'cancelled':  pct(cancelled_count),
    }

    
    today = timezone.now().date()
    weekly_rows = (
        orders
        .filter(created_at__gte=this_week_start)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .annotate(day=TruncDay('created_at'))
        .values('day')
        .annotate(revenue=Sum('total_amount'))
        .order_by('day')
    )
    daily_map  = {row['day'].strftime('%a'): float(row['revenue'] or 0) for row in weekly_rows}
    chart_data = [daily_map.get(d, 0) for d in ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']]

    top_stores = stores.annotate(order_count=Count('orders')).order_by('-order_count')[:5]

    latest_orders = (
        orders
        .select_related('customer', 'store', 'collection_point')
        .order_by('-created_at')[:5]
    )
    for o in latest_orders:
        o.total = o.total_amount

    return render(request, 'servicecentre/sc_home.html', {
        'sc':                      sc,
        'total_earnings':          this_week_earn,
        'earning_growth':          earning_growth,
        'total_store_orders':      total_store_orders,
        'total_cp_orders':         total_cp_orders,
        'new_orders_count':        new_orders_count,
        'completed_orders_count':  completed_orders_count,
        'new_store_orders':        new_store_orders,
        'new_cp_orders':           new_cp_orders,
        'total_customers_count':   total_customers_count,
        'customer_growth':         customer_growth,
        'total_orders':            total_orders,
        'order_status_percent':    order_status_percent,
        'chart_data':              json.dumps(chart_data),
        'top_stores':              top_stores,
        'latest_orders':           latest_orders,
        'total_stores':            stores.count(),
        'total_collection_points': cps.count(),
        'pending_count':           pending_count,
        'verified_count':          verified_count,
        'processing_count':        processing_count,
        'delivered_count':         delivered_count,
        'cancelled_count':         cancelled_count,
    })


# ─── Analytics ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_analytics(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    period = request.GET.get('period', 'last_week')
    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)

    today = timezone.now().date()
    if period == 'today':
        start_date = today
        chart_days = 1
    elif period == 'last_week':
        start_date = today - timedelta(days=7)
        chart_days = 7
    elif period == 'last_15_days':
        start_date = today - timedelta(days=15)
        chart_days = 15
    elif period == 'last_3_months':
        start_date = today - timedelta(days=90)
        chart_days = 90
    elif period == 'last_6_months':
        start_date = today - timedelta(days=180)
        chart_days = 180
    elif period == 'last_year':
        start_date = today - timedelta(days=365)
        chart_days = 365
    else:
        period     = 'last_month'
        start_date = today - timedelta(days=30)
        chart_days = 30

    all_orders   = _sc_orders(sc).filter(created_at__date__gte=start_date, created_at__date__lte=today)
    store_orders = all_orders.filter(collection_point__isnull=True)
    cp_orders    = all_orders.filter(collection_point__isnull=False)

    total_sales       = _revenue(all_orders)
    total_store_sales = _revenue(store_orders)
    total_cp_sales    = _revenue(cp_orders)

    total_orders_count = all_orders.count()
    store_orders_count = store_orders.count()
    cp_orders_count    = cp_orders.count()

    # ✅ Include verified in status breakdown
    pending_count    = all_orders.filter(order_status='Pending').count()
    verified_count   = all_orders.filter(order_status='verified').count()
    processing_count = all_orders.filter(order_status='Processing').count()
    shipped_count    = all_orders.filter(order_status='Shipped').count()
    delivered_count  = all_orders.filter(order_status='Delivered').count()
    cancelled_count  = all_orders.filter(order_status='Cancelled').count()

    top_customers = (
        Customer_db.objects
        .filter(Q(store__in=stores) | Q(orders__collection_point__in=cps))
        .filter(orders__created_at__date__gte=start_date)
        .exclude(orders__payment_status='Refunded')
        .exclude(orders__order_status='Cancelled')
        .annotate(total_spent=Sum('orders__total_amount'))
        .order_by('-total_spent')
        .distinct()[:5]
    )

    top_services = (
        ServiceOrderItem_db.objects
        .filter(order__in=all_orders, service__isnull=False)
        .exclude(order__payment_status='Refunded')
        .exclude(order__order_status='Cancelled')
        .values('service__service_name')
        .annotate(order_count=Count('id'))
        .order_by('-order_count')[:5]
    )

    chart_dates   = []
    chart_totals  = []
    store_totals  = []
    cp_totals     = []
    order_data    = []
    customer_data = []

    if chart_days <= 30:
        step = 1
        fmt  = '%d %b'
    elif chart_days <= 90:
        step = 7
        fmt  = '%d %b'
    else:
        step = 30
        fmt  = '%b %Y'

    d = start_date
    while d <= today:
        end_d     = min(d + timedelta(days=step - 1), today)
        day_all   = _sc_orders(sc).filter(created_at__date__gte=d, created_at__date__lte=end_d)
        day_store = day_all.filter(collection_point__isnull=True)
        day_cp    = day_all.filter(collection_point__isnull=False)
        new_custs = Customer_db.objects.filter(
            Q(store__in=stores) | Q(orders__collection_point__in=cps),
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        ).distinct().count()

        chart_dates.append(d.strftime(fmt))
        chart_totals.append(float(_revenue(day_all)))
        store_totals.append(float(_revenue(day_store)))
        cp_totals.append(float(_revenue(day_cp)))
        order_data.append(day_all.count())
        customer_data.append(new_custs)
        d += timedelta(days=step)

    top_stores_qs = (
        stores
        .filter(orders__created_at__date__gte=start_date)
        .exclude(orders__payment_status='Refunded')
        .exclude(orders__order_status='Cancelled')
        .annotate(sales=Sum('orders__total_amount'))
        .filter(sales__isnull=False)
        .order_by('-sales')[:5]
    )

    top_cps_qs = (
        cps
        .filter(orders__created_at__date__gte=start_date)
        .exclude(orders__payment_status='Refunded')
        .exclude(orders__order_status='Cancelled')
        .annotate(sales=Sum('orders__total_amount'))
        .filter(sales__isnull=False)
        .order_by('-sales')[:5]
    )

    return render(request, 'servicecentre/sc_analytics.html', {
        'sc':                  sc,
        'current_period':      period,
        'total_sales':         total_sales,
        'total_store_sales':   total_store_sales,
        'total_cp_sales':      total_cp_sales,
        'total_orders_count':  total_orders_count,
        'store_orders_count':  store_orders_count,
        'cp_orders_count':     cp_orders_count,
        'pending_count':       pending_count,
        'verified_count':      verified_count,
        'processing_count':    processing_count,
        'shipped_count':       shipped_count,
        'delivered_count':     delivered_count,
        'cancelled_count':     cancelled_count,
        'top_customers':       top_customers,
        'top_services':        top_services,
        'chart_dates_json':    json.dumps(chart_dates),
        'chart_totals_json':   json.dumps(chart_totals),
        'store_chart_json':    json.dumps(store_totals),
        'cp_chart_json':       json.dumps(cp_totals),
        'order_data_json':     json.dumps(order_data),
        'customer_data_json':  json.dumps(customer_data),
        # ✅ status_labels and values now include Verified
        'status_labels_json':  json.dumps(['Pending', 'Verified', 'Processing', 'Shipped', 'Delivered', 'Cancelled']),
        'status_values_json':  json.dumps([pending_count, verified_count, processing_count, shipped_count, delivered_count, cancelled_count]),
        'service_labels_json': json.dumps([s['service__service_name'].capitalize() for s in top_services]),
        'service_values_json': json.dumps([s['order_count'] for s in top_services]),
        'top_customer_labels_json': json.dumps([c.customer_name for c in top_customers]),
        'top_customer_values_json': json.dumps([float(c.total_spent or 0) for c in top_customers]),
        'store_labels':        json.dumps([s.store_name for s in top_stores_qs]),
        'store_values':        json.dumps([float(s.sales or 0) for s in top_stores_qs]),
        'store_colors':        json.dumps(CHART_COLORS[:top_stores_qs.count()]),
        'cp_labels':           json.dumps([c.collection_point_name for c in top_cps_qs]),
        'cp_values':           json.dumps([float(c.sales or 0) for c in top_cps_qs]),
        'cp_colors':           json.dumps(CHART_COLORS[:top_cps_qs.count()]),
    })


# ─── Stores ───────────────────────────────────────────────────────────────────

@sc_login_required
def sc_stores(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = (
        _sc_stores(sc)
        .annotate(collection_points_count=Count('collection_points'))
        .order_by('-created_at')
    )
    return render(request, 'servicecentre/sc_stores.html', {'sc': sc, 'stores': stores})


# ─── Store Detail ─────────────────────────────────────────────────────────────

@sc_login_required
def sc_store_detail(request, store_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    store = _sc_stores(sc).filter(pk=store_id).first()
    if not store:
        return redirect('sc_stores')

    if request.GET.get('export') == 'csv':
       
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{store.store_code}_orders.csv"'
        writer = csv.writer(response)
        writer.writerow(['Order ID', 'Customer', 'Payment Status', 'Total', 'Amount Paid', 'Balance Due', 'Date'])
        for o in ServiceOrder_db.objects.filter(store=store).select_related('customer').order_by('-created_at'):
            writer.writerow([
                o.order_id,
                o.customer.customer_name if o.customer else 'Guest',
                o.payment_status,
                o.total_amount,
                o.amount_paid,
                o.balance_due,
                o.created_at.strftime('%Y-%m-%d'),
            ])
        return response

    store_orders_qs = (
        ServiceOrder_db.objects
        .filter(store=store)
        .select_related('customer')
        .order_by('-created_at')
    )

    order_list = []
    for o in store_orders_qs:
        o.total = o.total_amount
        o.date  = o.created_at
        order_list.append(o)

    paginator = Paginator(order_list, 20)
    orders    = paginator.get_page(request.GET.get('page', 1))

    all_store_orders = ServiceOrder_db.objects.filter(store=store)
    total_revenue    = _revenue(all_store_orders)
    total_orders     = all_store_orders.count()
    pending_count    = all_store_orders.filter(order_status='Pending').count()
    verified_count   = all_store_orders.filter(order_status='verified').count()
    delivered_count  = all_store_orders.filter(order_status='Delivered').count()
    cancelled_count  = all_store_orders.filter(order_status='Cancelled').count()
    total_customers  = Customer_db.objects.filter(store=store).count()
    collection_points = store.collection_points.all()

    return render(request, 'servicecentre/sc_store_detail.html', {
        'sc':                sc,
        'store':             store,
        'orders':            orders,
        'total_revenue':     total_revenue,
        'total_orders':      total_orders,
        'pending_count':     pending_count,
        'verified_count':    verified_count,
        'delivered_count':   delivered_count,
        'cancelled_count':   cancelled_count,
        'total_customers':   total_customers,
        'collection_points': collection_points,
    })


# ─── Collection Points ────────────────────────────────────────────────────────

@sc_login_required
def sc_collection_points(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    return render(request, 'servicecentre/sc_collection_points.html', {
        'sc':                sc,
        'collection_points': _sc_collection_points(sc).order_by('-created_at'),
    })


# ─── Collection Point Detail ──────────────────────────────────────────────────

@sc_login_required
def sc_cp_detail(request, cp_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    cp = _sc_collection_points(sc).filter(pk=cp_id).first()
    if not cp:
        return redirect('sc_collection_points')

    cp_orders_qs = (
        ServiceOrder_db.objects
        .filter(collection_point=cp)
        .select_related('customer', 'store', 'service')
        .order_by('-created_at')
    )

    if request.GET.get('export') == 'csv':
       
        response = HttpResponse(content_type='text/csv')
        cp_name  = cp.collection_point_name or f'cp_{cp_id}'
        response['Content-Disposition'] = f'attachment; filename="{cp_name}_orders.csv"'
        writer = csv.writer(response)
        writer.writerow(['Order ID', 'Customer', 'Status', 'Payment', 'Total', 'Balance', 'Date'])
        for o in cp_orders_qs:
            writer.writerow([
                o.order_id,
                o.customer.customer_name if o.customer else '—',
                o.order_status,
                o.payment_status,
                o.total_amount,
                o.balance_due,
                o.created_at.strftime('%Y-%m-%d'),
            ])
        return response

    paginator = Paginator(cp_orders_qs, 20)
    orders    = paginator.get_page(request.GET.get('page'))

    total_revenue   = _revenue(cp_orders_qs)
    total_orders    = cp_orders_qs.count()
    pending_count   = cp_orders_qs.filter(order_status='Pending').count()
    verified_count  = cp_orders_qs.filter(order_status='verified').count()
    delivered_count = cp_orders_qs.filter(order_status='Delivered').count()
    cancelled_count = cp_orders_qs.filter(order_status='Cancelled').count()
    total_customers = (
        cp_orders_qs
        .exclude(customer__isnull=True)
        .values('customer')
        .distinct()
        .count()
    )

    return render(request, 'servicecentre/sc_collection_point_detail.html', {
        'sc':               sc,
        'cp':               cp,
        'orders':           orders,
        'total_revenue':    total_revenue,
        'total_orders':     total_orders,
        'pending_count':    pending_count,
        'verified_count':   verified_count,
        'delivered_count':  delivered_count,
        'cancelled_count':  cancelled_count,
        'total_customers':  total_customers,
    })

@sc_login_required
@require_POST
def sc_create_status_video_token(request, pk):

    sc = get_sc(request)

    if not sc:
        return JsonResponse({
            'success': False,
            'error': 'Unauthorized'
        }, status=401)

    order = get_object_or_404(
        ServiceOrder_db.objects.filter(
            Q(store__in=_sc_stores(sc)) |
            Q(collection_point__in=_sc_collection_points(sc))
        ),
        pk=pk
    )

    status = request.POST.get('status', '').strip()
    note = request.POST.get('note', '').strip()
    delivery_method = request.POST.get('delivery_method', '').strip()

    if status not in ('order_received', 'ready_for_delivery'):
        return JsonResponse({
            'success': False,
            'error': 'Invalid status'
        }, status=400)

    # ==========================================
    # VALIDATE DELIVERY METHOD
    # ==========================================

    if status == 'ready_for_delivery':

        allowed_methods = dict(READY_DELIVERY_METHOD_CHOICES)

        if delivery_method not in allowed_methods:
            return JsonResponse({
                'success': False,
                'error': 'Please select a valid delivery method.'
            }, status=400)

    else:
        delivery_method = None

    # ==========================================
    # CREATE A SEPARATE TOKEN FOR EVERY UPLOAD ATTEMPT
    # ==========================================

    record = SCStatusVideo_db.objects.create(
        order=order,
        status=status,
        note=note or None,
        delivery_method=delivery_method
    )

    upload_url = request.build_absolute_uri(
        reverse(
            'sc_status_video_upload',
            kwargs={'token': record.token}
        )
    )

    qr_url = (
        'https://api.qrserver.com/v1/create-qr-code/'
        '?size=250x250&data='
        + quote(upload_url, safe='')
    )

    return JsonResponse({
        'success': True,
        'token': str(record.token),
        'upload_url': upload_url,
        'qr_url': qr_url
    })

from django.views.decorators.http import require_http_methods


@require_http_methods(["GET", "POST"])
def sc_status_video_upload(request, token):

    record = get_object_or_404(
        SCStatusVideo_db.objects.select_related('order'),
        token=token
    )

    is_ajax = (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )

    # ==========================================
    # HELPER: ERROR RESPONSE
    # ==========================================

    def upload_error(message, status_code=400, current_record=None):

        current_record = current_record or record

        if is_ajax:
            return JsonResponse({
                'success': False,
                'error': message
            }, status=status_code)

        return render(
            request,
            'servicecentre/status_video_upload.html',
            {
                'record': current_record,
                'error': message,
                'already_uploaded': bool(current_record.video)
            },
            status=status_code
        )

    # ==========================================
    # GET - SHOW VIDEO UPLOAD PAGE
    # ==========================================

    if request.method == 'GET':

        return render(
            request,
            'servicecentre/status_video_upload.html',
            {
                'record': record,
                'already_uploaded': bool(record.video)
            }
        )

    # ==========================================
    # POST - RECEIVE VIDEO
    # ==========================================

    video = request.FILES.get('video')

    if not video:
        return upload_error(
            'Please select or record a video.'
        )

    if not (video.content_type or '').startswith('video/'):
        return upload_error(
            'Please upload a valid video file.'
        )

    try:

        with transaction.atomic():

            locked = SCStatusVideo_db.objects.select_for_update().get(
                pk=record.pk
            )

            # ======================================
            # ONE-TIME UPLOAD PROTECTION
            # ======================================

            if locked.video:
                return upload_error(
                    'This upload link has already been used.',
                    409,
                    locked
                )

            order = ServiceOrder_db.objects.select_for_update().get(
                pk=locked.order_id
            )

            # ======================================
            # READY FOR DELIVERY VALIDATION
            # ======================================

            if locked.status == 'ready_for_delivery':

                if order.order_status == 'Cancelled':
                    return upload_error(
                        'This order has been cancelled.',
                        400,
                        locked
                    )

                if order.status_logs.filter(
                    note__startswith='SC_FINAL_PAYMENT_REQUEST'
                ).exists():
                    return upload_error(
                        'Final payment request already exists.',
                        409,
                        locked
                    )

                payment_method = (
                    order.payment_method or ''
                ).strip().lower()

                is_online = payment_method == 'online'

                is_offline = payment_method in (
                    'cash_on_hand',
                    'cash_on_delivery'
                )

                fully_paid = (
                    order.payment_status == 'Paid'
                    and order.amount_paid >= order.grand_total
                )

                admin_approved = (
                    order.order_status == 'verified'
                    or order.status_logs.filter(
                        note__startswith=(
                            'Order approved by Admin after payment verification.'
                        )
                    ).exists()
                )

                can_process = (
                    (is_online and fully_paid)
                    or (
                        is_offline
                        and admin_approved
                        and order.amount_paid > 0
                    )
                    or (
                        not is_online
                        and not is_offline
                        and admin_approved
                        and order.amount_paid > 0
                    )
                )

                if not can_process:
                    return upload_error(
                        'Payment/Admin approval is required.',
                        403,
                        locked
                    )

                # ======================================
                # VALIDATE DELIVERY METHOD
                # ======================================

                allowed_methods = dict(READY_DELIVERY_METHOD_CHOICES)

                if locked.delivery_method not in allowed_methods:
                    return upload_error(
                        'Delivery method is missing. Please create a new upload link.',
                        400,
                        locked
                    )

            # ======================================
            # SAVE VIDEO
            # ======================================

            locked.video = video
            locked.uploaded_at = timezone.now()

            locked.save(update_fields=[
                'video',
                'uploaded_at'
            ])

            # ======================================
            # CREATE STATUS HISTORY
            # ======================================

            SCStatusUpdate_db.objects.create(
                order=order,
                status=locked.status,
                note=locked.note,
                updated_by='Service Centre'
            )
            # ======================================
            # READY FOR DELIVERY
            # ======================================

            if locked.status == 'ready_for_delivery':

                order.ready_delivery_method = locked.delivery_method

                if locked.delivery_method == 'service_centre_pickup':
                    order.order_status = 'Ready'

                elif locked.delivery_method == 'india_post_pickup':
                    order.order_status = 'Shipped'

                order.save(update_fields=[
                    'order_status',
                    'ready_delivery_method'
                ])

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status=order.order_status,
                    payment_status=order.payment_status,
                    note=(
                        'SC_FINAL_PAYMENT_REQUEST: '
                        'Service Centre completed the work and requests '
                        'Admin to collect the remaining payment and finalize '
                        f'order. Balance due: {order.balance_due}.'
                    ),
                    updated_by='Service Centre'
                )
        # ==========================================
        # SUCCESS RESPONSE
        # ==========================================

        redirect_url = reverse(
            'sc_order_detail',
            kwargs={'pk': record.order_id}
        )

        if is_ajax:
            return JsonResponse({
                'success': True,
                'message': 'Video uploaded and status updated successfully.',
                'redirect_url': redirect_url
            })

        return redirect(redirect_url)

    except Exception:
        return upload_error(
            'Video upload failed. Please try again.',
            500
        )


@sc_login_required
@require_POST
def sc_delete_status_video(request, pk):

    sc = get_sc(request)

    video_record = get_object_or_404(
        SCStatusVideo_db,
        pk=pk
    )

    order = video_record.order
    video_name = (
        video_record.video.name
        if video_record.video else None
    )
    with transaction.atomic():
        # Find matching status history
        status_update = SCStatusUpdate_db.objects.filter(
            order=order,
            status=video_record.status,
            note=video_record.note,
            updated_by='Service Centre',
            created_at__gte=video_record.uploaded_at
        ).order_by('-created_at').first()

        previous_status = None

        if status_update:

            # Get previous service stage
            # previous_update = SCStatusUpdate_db.objects.filter(
            #     order=order,
            #     created_at__lt=status_update.created_at
            # ).order_by('-created_at').first()
            previous_update = SCStatusUpdate_db.objects.filter(
                order=order,
                created_at__lt=status_update.created_at
            ).order_by('-created_at').first()
            if previous_update:
                previous_status = previous_update.status

            # Delete only this video's status history
            status_update.delete()

        # If ready_for_delivery video is deleted,
        # remove its final payment request log.
        if video_record.status == 'ready_for_delivery':

            order.status_logs.filter(
                note__startswith='SC_FINAL_PAYMENT_REQUEST',
                updated_by='Service Centre'
            ).delete()

        # Delete video database record
        video_record.delete()

        # Restore previous main order status
        # ==========================================================
        # RESTORE PREVIOUS MAIN ORDER STATUS
        # ==========================================================

        status_map = {
            'pending': 'Pending',
            'received': 'Pending',
            'order_received': 'Pending',
            'pickup_scheduled': 'Pending',
            'item_collected': 'Processing',
            'inspection': 'Processing',
            'processing': 'Processing',
            'work_in_progress': 'Processing',
            'finishing_polishing': 'Processing',
            'quality_check': 'Processing',
            'ready_for_delivery': 'Processing',
            'shipped': 'Shipped',
            'cancelled': 'Cancelled',
        }

        restored_status = None

        if previous_status:
            restored_status = status_map.get(
                previous_status.lower().strip()
            )

        if video_record.status == 'ready_for_delivery' and not restored_status:
            restored_status = 'Processing'

        if restored_status:
            order.order_status = restored_status
            order.save(update_fields=['order_status'])

    # Delete physical video file
    if video_name:
        try:
            default_storage.delete(video_name)
        except PermissionError:
            messages.warning(
                request,
                'Video record deleted, but physical file is in use.'
            )

    messages.success(
        request,
        'Video deleted. Previous order status restored successfully.'
    )

    return redirect(
        'sc_order_detail',
        pk=order.pk
    )



# ─── All Orders ───────────────────────────────────────────────────────────────
@sc_login_required
def sc_all_orders(request):

    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    active_status = request.GET.get(
        'status',
        'all'
    ).strip()

    date_from = request.GET.get(
        'date_from',
        ''
    ).strip()

    date_to = request.GET.get(
        'date_to',
        ''
    ).strip()
    collection_point_id = request.GET.get(
        'collection_point',
        ''
    ).strip()
    query = request.GET.get(
        'q',
        ''
    ).strip()
    

    # ----------------------------------------------------------
    # ALL ORDERS AVAILABLE FOR THIS SERVICE CENTRE
    # ----------------------------------------------------------

    base_orders = _sc_orders(sc)
    collection_points = CollectionPoint_db.objects.filter(service_centre=sc)

    orders = (
        base_orders
        .select_related(
            'customer',
            'store',
            'service',
            'collection_point',
        )
    )

    # ----------------------------------------------------------
    # STATUS FILTER
    # ----------------------------------------------------------

    if active_status and active_status.lower() != 'all':

        orders = orders.filter(
            order_status=active_status
        )

    # COLLECTION POINT FILTER

    if collection_point_id:
        orders = orders.filter(
            collection_point_id=collection_point_id
        )
    # -----------

    # -----------------------------------------------
    # DATE FILTER
    # ----------------------------------------------------------

    if date_from:
        orders = orders.filter(
            created_at__date__gte=date_from
        )

    if date_to:
        orders = orders.filter(
            created_at__date__lte=date_to
        )

    # ----------------------------------------------------------
    # SEARCH
    # ----------------------------------------------------------

    if query:

        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query) |
            Q(store__store_name__icontains=query) |
            Q(
                collection_point__collection_point_name__icontains=query
            )
        )

    orders = orders.order_by(
        '-created_at'
    )

    # ----------------------------------------------------------
    # COUNTS
    # ----------------------------------------------------------

    total_orders = base_orders.count()

    pending_orders = base_orders.filter(
        order_status='Pending'
    ).count()

    processing_orders = base_orders.filter(
        order_status='Processing'
    ).count()

    shipped_orders = base_orders.filter(
        order_status='Shipped'
    ).count()

    delivered_orders = base_orders.filter(
        order_status='Delivered'
    ).count()

    cancelled_orders = base_orders.filter(
        order_status='Cancelled'
    ).count()

    # ----------------------------------------------------------
    # RENDER
    # ----------------------------------------------------------

    return render(
        request,
        'servicecentre/sc_all_orders.html',
        {
            'sc': sc,

            'orders': orders,

            'active_status':
                active_status,

            'query':
                query,

            'date_from':
                date_from,

            'date_to':
                date_to,

            'total_orders':
                total_orders,

            'pending_orders':
                pending_orders,

            'processing_orders':
                processing_orders,

            'shipped_orders':
                shipped_orders,

            'completed_orders':
                delivered_orders,

            'delivered_orders':
                delivered_orders,

            'cancelled_orders':
                cancelled_orders,

            'status_choices':
                ServiceOrder_db.STATUS_CHOICES,

            'collection_points': collection_points,
            'selected_collection_point': collection_point_id,
        }
    )
# ─── Store Orders ─────────────────────────────────────────────────────────────
@sc_login_required
def sc_store_orders(request):

    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)

    orders = (
        _sc_orders(sc)
        .filter(
            collection_point__isnull=True
        )
        .select_related(
            'customer',
            'store',
            'service',
            'collection_point',
        )
    )

    store_id = request.GET.get(
        'store',
        ''
    ).strip()

    status = request.GET.get(
        'status',
        ''
    ).strip()

    date_from = request.GET.get(
        'date_from',
        ''
    ).strip()

    date_to = request.GET.get(
        'date_to',
        ''
    ).strip()

    # ----------------------------------------------------------
    # STORE FILTER
    # ----------------------------------------------------------

    if store_id:

        orders = orders.filter(
            store_id=store_id
        )

    # ----------------------------------------------------------
    # STATUS FILTER
    # ----------------------------------------------------------

    if status:

        orders = orders.filter(
            order_status=status
        )

    # ----------------------------------------------------------
    # DATE FILTER
    # ----------------------------------------------------------

    if date_from:

        orders = orders.filter(
            created_at__date__gte=date_from
        )

    if date_to:

        orders = orders.filter(
            created_at__date__lte=date_to
        )

    orders = orders.order_by(
        '-created_at'
    )

    return render(
        request,
        'servicecentre/sc_store_orders.html',
        {
            'sc': sc,
            'stores': stores,
            'orders': orders,

            'selected_store':
                store_id,

            'selected_status':
                status,

            'date_from':
                date_from,

            'date_to':
                date_to,

            'status_choices':
                ServiceOrder_db.STATUS_CHOICES,
        }
    )
# ─── Scan ─────────────────────────────────────────────────────────────────────

@sc_login_required
def sc_scan(request):
    return render(request, 'servicecentre/sc_scan.html')


@sc_login_required
def sc_scan_lookup(request):
    
    raw = request.GET.get('barcode', '').strip()
    if not raw:
        return JsonResponse({'status': 'not_found'})
    if raw.startswith('http://') or raw.startswith('https://'):
        try:
            parsed  = urlparse(raw)
            params  = parse_qs(parsed.query)
            barcode = params.get('barcode', [None])[0]
            if not barcode:
                return JsonResponse({'status': 'not_found'})
        except Exception:
            return JsonResponse({'status': 'not_found'})
    else:
        barcode = raw.strip()
    try:
        scanner = Scanner_db.objects.select_related('current_order').get(scanner_label=barcode)
    except Scanner_db.DoesNotExist:
        return JsonResponse({'status': 'not_found'})
    if scanner.current_order:
        order = scanner.current_order
        sc = get_sc(request)
        if sc and not _sc_stores(sc).filter(id=order.store_id).exists():
            return JsonResponse({'status': 'not_found', 'message': 'Order does not belong to your service centre.'})
        return JsonResponse({
            'status':       'found',
            'order_id':     order.order_id,
            'redirect_url': f'/servicecentre/orders/{order.pk}/',
        })
    return JsonResponse({'status': 'no_order', 'barcode': barcode})


# ─── Collection Point Orders ──────────────────────────────────────────────────

@sc_login_required
def sc_cp_orders(request):
    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    cps = _sc_collection_points(sc)

    orders = (
        ServiceOrder_db.objects
        .filter(collection_point__in=cps)
        .select_related(
            'customer',
            'store',
            'collection_point',
            'service'
        )
        .order_by('-created_at')
    )

    cp_id = request.GET.get('cp', '').strip()
    status = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    query = request.GET.get('q', '').strip()

    if cp_id:
        orders = orders.filter(
            collection_point_id=cp_id
        )

    if status and status != 'all':
        orders = orders.filter(
            order_status=status
        )

    if date_from:
        orders = orders.filter(
            created_at__date__gte=date_from
        )

    if date_to:
        orders = orders.filter(
            created_at__date__lte=date_to
        )

    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query) |
            Q(store__store_name__icontains=query) |
            Q(
                collection_point__collection_point_name__icontains=query
            )
        )

    return render(
        request,
        'servicecentre/sc_cp_orders.html',
        {
            'sc': sc,
            'collection_points': cps,
            'orders': orders,
            'active_status': status or 'all',
            'query': query,
            'date_from': date_from,
            'date_to': date_to,
            'status_choices': ServiceOrder_db.STATUS_CHOICES,
        }
    )


# ─── Order Detail ─────────────────────────────────────────────────────────────


@sc_login_required
def sc_order_detail(request, pk):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)

    order = (
        ServiceOrder_db.objects
        .filter(Q(store__in=stores) | Q(collection_point__in=cps))
        .filter(pk=pk)
        .select_related('customer', 'store', 'service', 'service__category')
        .prefetch_related('items', 'transactions', 'status_logs', 'sc_status_updates', 'call_logs')
        .first()
    )

    if not order:
        messages.error(request, 'Order not found.')
        return redirect('sc_orders')

    scanner = Scanner_db.objects.filter(current_order=order).first()

    # PAYMENT / APPROVAL STATE
    amount_paid = order.amount_paid or Decimal('0')
    balance_due = order.balance_due or Decimal('0')
    grand_total = order.grand_total or Decimal('0')

    is_fully_paid = order.payment_status == 'Paid' and amount_paid >= grand_total
    payment_method = (order.payment_method or '').strip().lower()
    is_online_order = payment_method == 'online'
    is_offline_order = payment_method in ('cash_on_hand', 'cash_on_delivery')

    admin_approval_exists = order.status_logs.filter(
        note__startswith='Order approved by Admin after payment verification.'
    ).exists()

    is_admin_verified = order.order_status == 'verified' or admin_approval_exists

    can_start_service = (
        order.order_status != 'Cancelled'
        and (
            (is_online_order and is_fully_paid)
            or (is_offline_order and is_admin_verified and amount_paid > 0)
            or (
                not is_online_order
                and not is_offline_order
                and is_admin_verified
                and amount_paid > 0
            )
        )
    )

    # FINAL PAYMENT REQUEST
    final_payment_request_note = 'SC_FINAL_PAYMENT_REQUEST'
    final_payment_request_exists = order.status_logs.filter(
        note__startswith=final_payment_request_note
    ).exists()
    final_payment_requested = final_payment_request_exists

    # POST ACTIONS
    if request.method == 'POST':
        action = request.POST.get('action', '').strip()

        # CANCEL ORDER
        if action == 'cancel_order':
            if order.order_status in ('Delivered', 'Cancelled', 'Shipped'):
                messages.error(request, 'This order cannot be cancelled.')
                return redirect('sc_order_detail', pk=pk)

            cancellation_reason = request.POST.get('cancellation_reason', '').strip()
            if not cancellation_reason:
                messages.error(request, 'Please enter a cancellation reason.')
                return redirect('sc_order_detail', pk=pk)

            with transaction.atomic():
                order.order_status = 'Cancelled'
                order.cancellation_reason = cancellation_reason
                order.save(update_fields=['order_status', 'cancellation_reason'])

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status='Cancelled',
                    payment_status=order.payment_status,
                    note=f'SC_ORDER_CANCELLED: {cancellation_reason}',
                    updated_by=request.session.get('sc_name', 'Service Centre')
                )

            log_activity(
                actor_name=request.session.get('sc_name', 'Service Centre'),
                action="UPDATE",
                module="Orders",
                source="SC",
                comment=f"Order {order.order_id} cancelled. Reason: {cancellation_reason}"
            )
            messages.success(request, 'Order cancelled successfully.')

        # SERVICE CENTRE STATUS UPDATE
        elif action == 'sc_status_update':
            if order.order_status == 'Cancelled':
                messages.error(request, 'This order has been cancelled. Status updates are not allowed.')
                return redirect('sc_order_detail', pk=pk)

            if final_payment_request_exists:
                messages.info(request, 'The service is completed and the final-payment request is already with Admin. No further Service Centre stage updates are allowed.')
                return redirect('sc_order_detail', pk=pk)

            sc_status = request.POST.get('sc_status', '').strip()
            note = request.POST.get('sc_note', '').strip()
            valid_statuses = dict(SCStatusUpdate_db.SC_STATUS_CHOICES).keys()

            service_stage_values = {
                'order_received', 'pickup_scheduled', 'item_collected',
                'inspection', 'work_in_progress', 'finishing_polishing',
                'quality_check','completed','ready_for_delivery', 'other'
            }

            if sc_status not in valid_statuses or sc_status not in service_stage_values:
                messages.error(request, 'Invalid status selected.')
                return redirect('sc_order_detail', pk=pk)

            if sc_status == 'other' and not note:
                messages.error(request, 'Please add a note when selecting "Other".')
                return redirect('sc_order_detail', pk=pk)

            normalized_status = sc_status.lower().strip()

            if normalized_status in ('order_received', 'ready_for_delivery'):
                if normalized_status == 'ready_for_delivery':
                    if not can_start_service:
                        messages.error(request, 'This order is not approved for processing yet.')
                        return redirect('sc_order_detail', pk=pk)

                    if final_payment_request_exists:
                        messages.info(request, 'Admin final-payment request has already been sent for this order.')
                        return redirect('sc_order_detail', pk=pk)

                detail_url = reverse('sc_order_detail', kwargs={'pk': pk})
                query = urlencode({
                    'open_video_modal': normalized_status,
                    'video_note': note
                })
                return redirect(f'{detail_url}?{query}')

            processing_statuses = {
                'processing', 'inspection', 'work_in_progress',
                'finishing_polishing', 'quality_check', 'received'
            }

            if normalized_status in processing_statuses and not can_start_service:
                if is_offline_order:
                    messages.error(request, 'Admin payment approval is required before the Service Centre can start this order.')
                elif is_online_order and not is_fully_paid:
                    messages.error(request, 'Online payment is not completed. The Service Centre cannot start this order.')
                else:
                    messages.error(request, 'Payment/approval is required before the Service Centre can start this order.')
                return redirect('sc_order_detail', pk=pk)

            if normalized_status == 'delivered':
                messages.error(
                    request,
                    'Final delivery is handled by Admin.'
                )
                return redirect('sc_order_detail', pk=pk)

            SCStatusUpdate_db.objects.create(
                order=order,
                status=sc_status,
                note=note or None,
                updated_by=request.session.get('sc_name', 'Service Centre')
            )

            log_activity(
                actor_name=request.session.get('sc_name', 'Service Centre'),
                action="UPDATE",
                module="Orders",
                source="SC",
                comment=f"Service Centre updated Order {order.order_id}. Service Stage: {sc_status}. Note: {note or 'No additional note'}."
            )

            status_map = {
                'pending': 'Pending',
                'received': 'Pending',
                'processing': 'Processing',
                'inspection': 'Processing',
                'work_in_progress': 'Processing',
                'finishing_polishing': 'Processing',
                'quality_check': 'Processing',
                'completed': 'Completed',
                'shipped': 'Shipped',
                'cancelled': 'Cancelled'
            }

            new_order_status = status_map.get(normalized_status)
            if new_order_status:
                old_order_status = order.order_status
                if old_order_status != new_order_status:
                    order.order_status = new_order_status
                    order.save(update_fields=['order_status'])

            messages.success(request, 'Order status updated successfully.')

        # ADD MANUAL EXTRA CHARGE
        elif action == 'add_extra_charge':
            amount = request.POST.get('extra_amount', '').strip()
            note = request.POST.get('extra_note', '').strip()

            try:
                extra_amount = Decimal(amount)
                if extra_amount <= 0:
                    raise ValueError
            except Exception:
                messages.error(request, 'Enter a valid extra charge amount.')
                return redirect('sc_order_detail', pk=pk)

            if not note:
                messages.error(request, 'Please enter the reason for extra charge.')
                return redirect('sc_order_detail', pk=pk)

            with transaction.atomic():
                ExtraCharge_db.objects.create(
                    order=order,
                    amount=extra_amount,
                    reason=note,
                    payment_status='Pending'
                )
                order.total_amount += extra_amount
                order.save()

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status=order.order_status,
                    payment_status=order.payment_status,
                    note=f'SC_EXTRA_CHARGE: Amount={extra_amount}; Reason={note}',
                    updated_by=request.session.get('sc_name', 'Service Centre')
                )

            log_activity(
                actor_name=request.session.get('sc_name', 'Service Centre'),
                action="CREATE",
                module="Orders",
                source="SC",
                comment=f"Extra charge of ₹{extra_amount} added for Order {order.order_id}. Reason: {note}"
            )
            messages.success(request, 'Extra charge added successfully.')

        # ADD PRODUCT EXTRA CHARGE AS DRAFT
        elif action == 'add_product_extra_charge':
            product_id = request.POST.get('product_id', '').strip()
            quantity_value = request.POST.get('quantity', '1').strip()

            try:
                quantity = int(quantity_value)
                if quantity <= 0:
                    raise ValueError
            except (ValueError, TypeError):
                messages.error(request, 'Please enter a valid product quantity.')
                return redirect('sc_order_detail', pk=pk)

            product = Product_db.objects.filter(
                pk=product_id,
                category__status='active'
            ).select_related('category').first()

            if not product:
                messages.error(request, 'Selected product is not available.')
                return redirect('sc_order_detail', pk=pk)

            unit_price = product.price or Decimal('0.00')
            if unit_price <= 0:
                messages.error(request, 'Selected product has an invalid price.')
                return redirect('sc_order_detail', pk=pk)

            total_amount = unit_price * quantity
            product_note = f'{product.name} × {quantity}'

            with transaction.atomic():
                ExtraCharge_db.objects.create(
                    order=order,
                    product=product,
                    product_name=product.name,
                    quantity=quantity,
                    unit_price=unit_price,
                    amount=total_amount,
                    reason=product_note,
                    payment_status='Pending',
                    is_sent_to_customer=False
                )

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status=order.order_status,
                    payment_status=order.payment_status,
                    note=(
                        f'SC_PRODUCT_EXTRA_CHARGE_DRAFT: Product={product.name}; '
                        f'Quantity={quantity}; Unit Price={unit_price}; Total={total_amount}'
                    ),
                    updated_by=request.session.get('sc_name', 'Service Centre')
                )

            log_activity(
                actor_name=request.session.get('sc_name', 'Service Centre'),
                action="CREATE",
                module="Orders",
                source="SC",
                comment=f"Product {product.name} added as draft for Order {order.order_id}. Quantity: {quantity}."
            )
            messages.success(request, f'{product.name} added to the product list. Click Send to Pay when ready.')

        # EDIT DRAFT PRODUCT QUANTITY
        elif action == 'edit_product_extra_charge':
            charge_id = request.POST.get('charge_id', '')
            quantity_value = request.POST.get('quantity', '1').strip()

            charge = get_object_or_404(
                ExtraCharge_db,
                pk=charge_id,
                order=order,
                product__isnull=False,
                is_sent_to_customer=False
            )

            try:
                quantity = int(quantity_value)
                if quantity <= 0:
                    raise ValueError
            except (ValueError, TypeError):
                messages.error(request, 'Please enter a valid quantity.')
                return redirect('sc_order_detail', pk=pk)

            unit_price = charge.unit_price or Decimal('0.00')
            total_amount = unit_price * quantity

            charge.quantity = quantity
            charge.amount = total_amount
            charge.reason = f'{charge.product_name} × {quantity}'
            charge.save(update_fields=['quantity', 'amount', 'reason'])

            messages.success(request, 'Product quantity updated successfully.')

        # DELETE DRAFT PRODUCT
        elif action == 'delete_product_extra_charge':
            charge_id = request.POST.get('charge_id', '')

            charge = get_object_or_404(
                ExtraCharge_db,
                pk=charge_id,
                order=order,
                product__isnull=False,
                is_sent_to_customer=False
            )

            product_name = charge.product_name
            charge.delete()
            messages.success(request, f'{product_name} removed from the product list.')

                # SEND DRAFT PRODUCTS TO CUSTOMER
        elif action == 'send_product_extra_charges':

            with transaction.atomic():

                # Lock all unsent draft charges
                draft_charges = list(
                    ExtraCharge_db.objects
                    .select_for_update()
                    .filter(
                        order=order,
                        product__isnull=False,
                        is_sent_to_customer=False
                    )
                    .order_by('product_id')
                )

                if not draft_charges:
                    messages.error(request, 'No pending products to send.')
                    return redirect('sc_order_detail', pk=pk)

                # Calculate total quantity per product
                product_quantities = {}

                for charge in draft_charges:
                    product_id = charge.product_id

                    product_quantities[product_id] = (
                        product_quantities.get(product_id, 0)
                        + charge.quantity
                    )

                # Lock products and check available stock
                locked_products = {}
                insufficient_products = []

                for product_id, required_quantity in product_quantities.items():

                    product = (
                        Product_db.objects
                        .select_for_update()
                        .select_related('category')
                        .filter(
                            pk=product_id,
                            category__status='active'
                        )
                        .first()
                    )

                    if not product:
                        insufficient_products.append(
                            f'Product ID {product_id} is unavailable.'
                        )
                        continue

                    locked_products[product_id] = product

                    if product.stock < required_quantity:
                        insufficient_products.append(
                            f'{product.name}: Available stock {product.stock}, '
                            f'Required {required_quantity}.'
                        )

                # Do not send if any product has insufficient stock
                if insufficient_products:
                    messages.error(
                        request,
                        'Unable to send products. Stock is insufficient: '
                        + ' '.join(insufficient_products)
                    )
                    return redirect('sc_order_detail', pk=pk)

                # Calculate total amount
                total_to_send = sum(
                    (charge.amount for charge in draft_charges),
                    Decimal('0.00')
                )

                if total_to_send <= 0:
                    messages.error(request, 'Invalid product charge amount.')
                    return redirect('sc_order_detail', pk=pk)

                # REDUCE PRODUCT STOCK
                for product_id, required_quantity in product_quantities.items():

                    product = locked_products[product_id]

                    product.stock -= required_quantity

                    product.save(update_fields=['stock'])

                # Mark products as sent
                ExtraCharge_db.objects.filter(
                    pk__in=[charge.pk for charge in draft_charges]
                ).update(is_sent_to_customer=True)

                # Update order total
                order.total_amount = (
                    order.total_amount or Decimal('0.00')
                ) + total_to_send

                order.save(update_fields=['total_amount'])

                # Activity log
                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status=order.order_status,
                    payment_status=order.payment_status,
                    note=f'SC_PRODUCT_EXTRA_CHARGES_SENT: Total={total_to_send}',
                    updated_by=request.session.get(
                        'sc_name',
                        'Service Centre'
                    )
                )

            log_activity(
                actor_name=request.session.get(
                    'sc_name',
                    'Service Centre'
                ),
                action="UPDATE",
                module="Orders",
                source="SC",
                comment=(
                    f"Product extra charges of ₹{total_to_send} sent "
                    f"to customer for Order {order.order_id}. "
                    f"Product stock updated."
                )
            )

            messages.success(
                request,
                f'Product charges of ₹{total_to_send} sent to customer. Stock updated successfully.'
            )

        # RESET SCANNER
        elif action == 'reset_scanner':
            linked_scanner = Scanner_db.objects.filter(current_order=order).first()

            if linked_scanner:
                label = linked_scanner.scanner_label
                linked_scanner.reset()

                OrderStatusLog_db.objects.create(
                    order=order,
                    order_status=order.order_status,
                    payment_status=order.payment_status,
                    note=f'Scanner tag {label} reset — now available for reuse.',
                    updated_by=request.session.get('sc_name', 'Service Centre')
                )

                log_activity(
                    actor_name=request.session.get('sc_name', 'Service Centre'),
                    action="UPDATE",
                    module="Orders",
                    source="SC",
                    comment=f"Scanner tag {label} reset for Order {order.order_id}. Scanner is now available for reuse."
                )
                messages.success(request, 'Scanner tag reset successfully.')
            else:
                messages.info(request, 'No active scanner tag is linked to this order.')

        # CALL LOG
        elif action == 'log_call':
            call_status = request.POST.get('call_status', '').strip()

            if call_status in dict(CallLog_db.CALL_STATUS_CHOICES):
                CallLog_db.objects.create(
                    order=order,
                    call_status=call_status,
                    called_by=request.session.get('sc_name', 'Service Centre')
                )

                log_activity(
                    actor_name=request.session.get('sc_name', 'Service Centre'),
                    action="CREATE",
                    module="Orders",
                    source="SC",
                    comment=f"Call status '{call_status}' logged for Order {order.order_id} by Service Centre."
                )
                messages.success(request, 'Call status logged successfully.')
            else:
                messages.error(request, 'Invalid call status.')

        # UPDATE TRACKING DETAILS
        elif action == 'update_tracking_details':
            latest_status = (
                order.sc_status_updates
                .order_by('-created_at')
                .values_list('status', flat=True)
                .first()
            )

            is_ready_for_delivery = (
                order.order_status == 'Shipped'
                or latest_status == 'ready_for_delivery'
            )

            if not is_ready_for_delivery:
                messages.error(request, 'Tracking details can be added only after the order is Ready for Delivery.')
                return redirect('sc_order_detail', pk=pk)

            tracking_id = request.POST.get('tracking_id', '').strip()
            tracking_url = request.POST.get('tracking_url', '').strip()

            if not tracking_id or not tracking_url:
                messages.error(request, 'Please enter both Tracking ID and Tracking URL.')
                return redirect('sc_order_detail', pk=pk)

            from django.core.validators import URLValidator
            from django.core.exceptions import ValidationError

            try:
                URLValidator()(tracking_url)
            except ValidationError:
                messages.error(request, 'Please enter a valid Tracking URL.')
                return redirect('sc_order_detail', pk=pk)

            order.tracking_id = tracking_id
            order.tracking_url = tracking_url
            order.save(update_fields=['tracking_id', 'tracking_url'])

            log_activity(
                actor_name=request.session.get('sc_name', 'Service Centre'),
                action="UPDATE",
                module="Orders",
                source="SC",
                comment=f"Tracking details updated for Order {order.order_id}. Tracking ID: {tracking_id}."
            )
            messages.success(request, 'Tracking details saved successfully.')

        return redirect('sc_order_detail', pk=pk)

    # ORDER DISPLAY DATA
    order_items = list(order.items.select_related('service', 'service__category'))

    if not order_items:
        class _Item:
            def __init__(self, o):
                self.service = o.service
                self.price = o.total_amount
                self.quantity = 1
                self.total_price = o.total_amount
                self.notes = o.special_instructions

        order_items = [_Item(order)]

    # TRANSACTIONS
    total_paid_txn = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    last_txn = order.transactions.order_by('transaction_no').last()

    # SERVICE CENTRE STATUS HISTORY
    sc_status_updates = order.sc_status_updates.order_by('-created_at')
    latest_sc_status = sc_status_updates.first()

    # READY FOR DELIVERY CHECK
    is_ready_for_delivery = (
        order.order_status == 'Shipped'
        or (latest_sc_status and latest_sc_status.status == 'ready_for_delivery')
    )

    # REFRESH PAYMENT VALUES
    amount_paid = order.amount_paid or Decimal('0')
    balance_due = order.balance_due or Decimal('0')
    grand_total = order.grand_total or Decimal('0')

    is_fully_paid = order.payment_status == 'Paid' and amount_paid >= grand_total
    is_online_order = (order.payment_method or '').strip().lower() == 'online'
    is_offline_order = (order.payment_method or '').strip().lower() in ('cash_on_hand', 'cash_on_delivery')

    # ADMIN APPROVAL
    admin_approval_exists = order.status_logs.filter(
        note__startswith='Order approved by Admin after payment verification.'
    ).exists()

    is_admin_verified = order.order_status == 'verified' or admin_approval_exists

    can_start_service = (
        order.order_status != 'Cancelled'
        and (
            (is_online_order and is_fully_paid)
            or (is_offline_order and is_admin_verified and amount_paid > 0)
            or (
                not is_online_order
                and not is_offline_order
                and is_admin_verified
                and amount_paid > 0
            )
        )
    )

    # ==========================================
    # EXTRA CHARGE HISTORY
    # ==========================================

    extra_charge_logs = order.status_logs.filter(
        note__startswith='SC_EXTRA_CHARGE:'
    ).order_by('-created_at')


    # MANUAL EXTRA CHARGES ONLY
    extra_charges = ExtraCharge_db.objects.filter(
        order=order,
        product__isnull=True
    ).order_by('-created_at')


    # ALL PRODUCT CHARGES: DRAFT + SENT
    product_extra_charges = ExtraCharge_db.objects.filter(
        order=order,
        product__isnull=False
    ).select_related('product').order_by('-created_at')


    # SENT PRODUCT CHARGES ONLY
    sent_product_charges = product_extra_charges.filter(
        is_sent_to_customer=True
    )
    sent_product_total = sum((charge.amount or Decimal('0.00')
        for charge in sent_product_charges
            ),Decimal('0.00')
    )


        # ==========================================
    # COMBINED BILL ITEMS
    # ==========================================

    bill_items = []

    # 1. SERVICE ITEMS
    for item in order_items:
        bill_items.append({
            'name': (
                item.service.get_service_name_display()
                if item.service else 'Service'
            ),
            'quantity': item.quantity,
            'amount': item.total_price or Decimal('0.00'),
        })

    # 2. MANUAL EXTRA CHARGES
    for charge in extra_charges:
        bill_items.append({
            'name': charge.reason or 'Extra Charge',
            'quantity': 1,
            'amount': charge.amount or Decimal('0.00'),
        })

    # 3. SENT PRODUCT CHARGES
    for charge in sent_product_charges:
        bill_items.append({
            'name': charge.product_name or (
                charge.product.name if charge.product else 'Product'
            ),
            'quantity': charge.quantity or 1,
            'amount': charge.amount or Decimal('0.00'),
        })

    # ==========================================
    # BILL SUBTOTAL
    # Service + Manual Extra + Sent Products
    # ==========================================

    subtotal = sum(
        (item['amount'] for item in bill_items),
        Decimal('0.00')
    )
     # ==========================================
    # COUPON DISCOUNT
    # ==========================================

    coupon_discount = order.discount_amount or Decimal('0.00')
    coupon = order.coupon
    # ==========================================
    # GST CALCULATION FOR BILL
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

        # GST on complete bill subtotal
        gst_base_amount = max(
            Decimal('0.00'),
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

            # GST already included in subtotal
            bill_grand_total = subtotal

        else:

            gst_amount = (
                gst_base_amount * gst_rate / Decimal('100')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            bill_grand_total = (
                subtotal - coupon_discount + gst_amount
            )

        half_gst_rate = gst_rate / Decimal('2')

        cgst_amount = (
            gst_amount / Decimal('2')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )

        sgst_amount = gst_amount - cgst_amount

    else:
        bill_grand_total = subtotal   


    # ==========================================
    # PRODUCT TOTALS
    # ==========================================

    # Draft products waiting to be sent
    draft_product_charges = product_extra_charges.filter(
        is_sent_to_customer=False
    )

    # Sent products total
    product_extra_total = sum(
        (charge.amount for charge in sent_product_charges),
        Decimal('0.00')
    )

    # Draft products total
    draft_product_total = sum(
        (charge.amount for charge in draft_product_charges),
        Decimal('0.00')
    )

    active_products = Product_db.objects.filter(
        category__status='active'
    ).select_related('category').order_by('name')

    # UPLOADED STATUS VIDEOS
    status_videos = SCStatusVideo_db.objects.filter(
        order=order,
        video__isnull=False
    ).order_by('-uploaded_at')

    # RENDER DETAIL PAGE
    return render(
        request,
        'servicecentre/sc_order_detail.html',
        {
            'sc': sc,
            'order': order,
            'open_video_modal': request.GET.get('open_video_modal', ''),
            'video_note': request.GET.get('video_note', ''),
            'order_items': order_items,
            'scanner': scanner,
            'status_videos': status_videos,
            'extra_charge_logs': extra_charge_logs,
            'extra_charges': extra_charges,
            'status_logs': order.status_logs.order_by('-created_at'),
            'call_logs': order.call_logs.order_by('-called_at'),
            'call_status_choices': CallLog_db.CALL_STATUS_CHOICES,
            'subtotal': subtotal,
            'gst_enabled': gst_enabled,
            'gst_rate': gst_rate,
            'gst_amount': gst_amount,
            'half_gst_rate': half_gst_rate,
            'cgst_amount': cgst_amount,
            'sgst_amount': sgst_amount,
            'delivery_charge': order.delivery_charge,
            'grand_total': grand_total,
            'amount_paid': amount_paid,
            'balance_due': balance_due,
            'total_paid_txn': total_paid_txn,
            'last_txn': last_txn,
            'sc_status_updates': sc_status_updates,
            'latest_sc_status': latest_sc_status,
            'sc_status_choices': SCStatusUpdate_db.SC_STATUS_CHOICES,
            'is_online_order': is_online_order,
            'is_offline_order': is_offline_order,
            'is_fully_paid': is_fully_paid,
            'is_admin_verified': is_admin_verified,
            'admin_approval_exists': admin_approval_exists,
            'can_start_service': can_start_service,
            'final_payment_request_exists': final_payment_request_exists,
            'final_payment_requested': final_payment_requested,
            'is_ready_for_delivery': is_ready_for_delivery,
            'active_products': active_products,
            'product_extra_charges': product_extra_charges,
            'product_extra_total': product_extra_total,
            'sent_product_charges': sent_product_charges,
            'sent_product_total': sent_product_total,
            'draft_product_charges': draft_product_charges,
            'draft_product_total': draft_product_total,
            'bill_items': bill_items,
            'bill_grand_total': bill_grand_total,
            'coupon_discount': coupon_discount,
            'coupon': coupon,
        }
    )

@sc_login_required
def sc_order_status_check(request, pk):

    if request.method != 'GET':
        return JsonResponse(
            {'success': False, 'error': 'Invalid request method.'},
            status=405
        )

    sc = get_sc(request)

    if not sc:
        return JsonResponse(
            {'success': False, 'error': 'Session expired.'},
            status=401
        )

    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)

    order = ServiceOrder_db.objects.filter(
        Q(store__in=stores) | Q(collection_point__in=cps),
        pk=pk
    ).first()

    if not order:
        return JsonResponse(
            {'success': False, 'error': 'Order not found.'},
            status=404
        )

    latest_update = (
        SCStatusUpdate_db.objects
        .filter(order=order)
        .order_by('-created_at', '-pk')
        .first()
    )

    response = JsonResponse({
        'success': True,
        'order_status': order.order_status,
        'latest_sc_status_id': (
            latest_update.pk if latest_update else None
        ),
    })

    response['Cache-Control'] = 'no-store, no-cache, must-revalidate'
    return response

# ─── Customers ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_customers(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)
    customers = (
        Customer_db.objects
        .filter(Q(store__in=stores) | Q(orders__collection_point__in=cps))
        .distinct()
        .annotate(order_count=Count('orders'))
        .order_by('-created_at')
    )
    return render(request, 'servicecentre/sc_customers.html', {'sc': sc, 'customers': customers})




# -------QR image download -------
import re
import os
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
@sc_login_required
def sc_download_scanner_qr(request, scanner_id):
    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    # Logged-in Service Centre-inu access ulla orders mathram
    allowed_orders = ServiceOrder_db.objects.filter(
        Q(store__in=_sc_stores(sc)) |
        Q(collection_point__in=_sc_collection_points(sc))
    )

    scanner = get_object_or_404(
        Scanner_db.objects.select_related('current_order').filter(
            pk=scanner_id,
            current_order__in=allowed_orders
        )
    )

    if not scanner.qr_code:
        messages.error(request, 'QR code image not found.')
        return redirect('sc_order_detail', pk=scanner.current_order.pk)
    # Print: Original QR image only
    if request.GET.get('print') == '1':

        import mimetypes

        content_type, _ = mimetypes.guess_type(scanner.qr_code.name)

        with scanner.qr_code.open('rb') as qr_file:
            image_data = qr_file.read()

        response = HttpResponse(
            image_data,
            content_type=content_type or 'image/png'
        )

        response['Content-Disposition'] = 'inline; filename="scanner_qr.png"'

        return response
    # Existing QR image open cheyyuka
    with scanner.qr_code.open('rb') as qr_file:
        qr_image = Image.open(qr_file).convert('RGB')

    # Final image size
    width, height = 600, 520

    canvas = Image.new('RGB', (width, height), 'white')
    draw = ImageDraw.Draw(canvas)

    # Font loading
    def get_font(size, bold=False):
        font_paths = [
            'C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold
            else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        ]

        for path in font_paths:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)

        return ImageFont.load_default()

    title_font = get_font(28, bold=True)
    subtitle_font = get_font(18)
    tag_font = get_font(30, bold=True)

    # Main heading
    title = "SCANNER QR CODE"
    title_box = draw.textbbox((0, 0), title, font=title_font)
    title_width = title_box[2] - title_box[0]

    draw.text(
        ((width - title_width) / 2, 28),
        title,
        fill='#263746',
        font=title_font
    )

    # Subtitle
    subtitle = "SCAN TO IDENTIFY"
    subtitle_box = draw.textbbox((0, 0), subtitle, font=subtitle_font)
    subtitle_width = subtitle_box[2] - subtitle_box[0]

    draw.text(
        ((width - subtitle_width) / 2, 88),
        subtitle,
        fill='#666666',
        font=subtitle_font
    )

    # QR card
    card_size = 296
    card_x = (width - card_size) // 2
    card_y = 130

    draw.rounded_rectangle(
        (
            card_x,
            card_y,
            card_x + card_size,
            card_y + card_size
        ),
        radius=24,
        outline='#eeeeee',
        width=2,
        fill='white'
    )

    # Existing QR image resize
    qr_size = 240
    qr_image = qr_image.resize(
        (qr_size, qr_size),
        Image.Resampling.LANCZOS
    )

    qr_x = (width - qr_size) // 2
    qr_y = card_y + (card_size - qr_size) // 2

    canvas.paste(qr_image, (qr_x, qr_y))

    # Scanner label
    tag_text = scanner.scanner_label
    tag_box = draw.textbbox((0, 0), tag_text, font=tag_font)
    tag_width = tag_box[2] - tag_box[0]

    draw.text(
        ((width - tag_width) / 2, 455),
        tag_text,
        fill='#263746',
        font=tag_font
    )

    # PNG output
    image_buffer = BytesIO()
    canvas.save(image_buffer, format='PNG')
    image_buffer.seek(0)

    # Filename = Order ID
    order_id = re.sub(
        r'[^A-Za-z0-9._-]',
        '_',
        str(scanner.current_order.order_id)
    )

    response = HttpResponse(
        image_buffer.getvalue(),
        content_type='image/png'
    )

    response['Content-Disposition'] = (
        f'attachment; filename="{order_id}.png"'
    )

    return response

# ─── Customers ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_customer_detail(request, customer_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)
    customer = get_object_or_404(Customer_db, id=customer_id)

    if not (
        Customer_db.objects.filter(id=customer_id, store__in=stores).exists() or
        ServiceOrder_db.objects.filter(customer=customer, collection_point__in=cps).exists()
    ):
        return redirect('sc_customers')

    orders = ServiceOrder_db.objects.filter(
        customer=customer
    ).filter(
        Q(store__in=stores) | Q(collection_point__in=cps)
    ).select_related('service', 'service__category').prefetch_related('items__service').order_by('-created_at')

    total_spent = (
        orders
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    )
    total_orders = orders.count()
    delivered    = orders.filter(order_status='Delivered').count()
    pending      = orders.filter(order_status='Pending').count()

    paginator = Paginator(orders, 20)
    orders    = paginator.get_page(request.GET.get('page'))

    return render(request, 'servicecentre/sc_customer_detail.html', {
        'sc':             sc,
        'customer':       customer,
        'orders':         orders,
        'total_spent':    total_spent,
        'total_orders':   total_orders,
        'completed':      delivered,
        'pending_orders': pending,
    })


# ─── Reports ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_order_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    orders = _sc_orders(sc).select_related('customer', 'store', 'service')
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()
    status    = request.GET.get('status', '').strip()
    if date_from: orders = orders.filter(created_at__date__gte=date_from)
    if date_to:   orders = orders.filter(created_at__date__lte=date_to)
    if status:    orders = orders.filter(order_status=status)
    orders = orders.order_by('-created_at')

    return render(request, 'servicecentre/sc_order_report.html', {
        'sc':            sc,
        'orders':        orders,
        'total_revenue': _revenue(orders),
        'total_count':   orders.count(),
        'delivered':     orders.filter(order_status='Delivered').count(),
        'verified':      orders.filter(order_status='verified').count(),
        'pending':       orders.filter(order_status='Pending').count(),
        'cancelled':     orders.filter(order_status='Cancelled').count(),
        'date_from':     date_from,
        'date_to':       date_to,
        'status':        status,
    })


@sc_login_required
def sc_customer_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)

    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

   
    customers = (
        Customer_db.objects
        .filter(Q(store__in=stores) | Q(orders__collection_point__in=cps))
        .distinct()
        .annotate(
            order_count = Count('orders', distinct=True),
            total_spent = Coalesce(
                Sum(
                    'orders__total_amount',
                    filter=(
                        ~Q(orders__payment_status='Refunded') &
                        ~Q(orders__order_status='Cancelled')
                    ),
                ),
                Decimal('0'),
                output_field=DF(),
            )
        )
        .order_by('-total_spent')
    )

    if date_from: customers = customers.filter(created_at__date__gte=date_from)
    if date_to:   customers = customers.filter(created_at__date__lte=date_to)

    return render(request, 'servicecentre/sc_customer_report.html', {
        'sc':               sc,
        'customers':        customers,
        'total_customers':  customers.count(),
        'total_revenue':    customers.aggregate(s=Sum('total_spent'))['s'] or 0,
        'repeat_customers': customers.filter(order_count__gt=1).count(),
        'date_from':        date_from,
        'date_to':          date_to,
    })


@sc_login_required
def sc_product_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    items = (
        ServiceOrder_db.objects
        .filter(store__in=stores)
        .exclude(payment_status='Refunded')
        .exclude(order_status='Cancelled')
        .values('product_type', 'service__service_name', 'service__category__category_name')
        .annotate(total_qty=Count('id'), total_revenue=Sum('total_amount'))
        .order_by('-total_revenue')
    )
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()
    if date_from: items = items.filter(created_at__date__gte=date_from)
    if date_to:   items = items.filter(created_at__date__lte=date_to)

    return render(request, 'servicecentre/sc_product_report.html', {
        'sc':          sc,
        'items':       items,
        'grand_total': items.aggregate(s=Sum('total_revenue'))['s'] or 0,
        'grand_qty':   items.aggregate(q=Sum('total_qty'))['q'] or 0,
        'date_from':   date_from,
        'date_to':     date_to,
    })


# ─── Profile ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_profile(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    if request.method == 'POST':
        action = request.POST.get('action', 'profile')

        if action == 'profile':
            sc.service_centre_name = request.POST.get('service_centre_name', sc.service_centre_name).strip()
            sc.operator_full_name  = request.POST.get('operator_full_name',  sc.operator_full_name).strip()
            sc.operator_phone      = request.POST.get('operator_phone',      sc.operator_phone).strip()
            sc.operator_email      = request.POST.get('operator_email',      sc.operator_email).strip()
            sc.location            = request.POST.get('location',            sc.location).strip()
            sc.pincode             = request.POST.get('pincode',             sc.pincode or '').strip() or None
            sc.address             = request.POST.get('address',             sc.address or '').strip()
            sc.save()
            log_activity(
                actor_name=request.session.get(
                    'sc_name', 'Service Centre'
                ),
                action="UPDATE",
                module="Profile",
                source="SC",
                comment=(
                    f"Service Centre profile updated: "
                    f"{sc.service_centre_name or sc.service_centre_code}."
                )
            )
            request.session['sc_name'] = sc.service_centre_name or sc.service_centre_code
            messages.success(request, 'Profile updated successfully.')

        elif action == 'password':
            current = request.POST.get('current_password', '').strip()
            new_pw  = request.POST.get('new_password', '').strip()
            confirm = request.POST.get('confirm_password', '').strip()

            if sc.password != current:
                messages.error(request, 'Current password is incorrect.')
            elif new_pw != confirm:
                messages.error(request, 'New passwords do not match.')
            elif len(new_pw) < 6:
                messages.error(request, 'Password must be at least 6 characters.')
            else:
                sc.password = new_pw
                sc.save()
                log_activity(
                    actor_name=request.session.get(
                        'sc_name', 'Service Centre'
                    ),
                    action="UPDATE",
                    module="Profile",
                    source="SC",
                    comment="Service Centre password changed successfully."
                )
                messages.success(request, 'Password changed successfully.')

        return redirect('sc_profile')

    return render(request, 'servicecentre/sc_profile.html', {'sc': sc})


# ─── Reviews ──────────────────────────────────────────────────────────────────



@sc_login_required
def sc_reviews(request):
    sc_id = request.session.get('sc_id')
    sc    = ServiceCentre_db.objects.get(id=sc_id)

    tab           = request.GET.get('tab', 'active')
    search        = request.GET.get('search', '').strip()
    rating_filter = request.GET.get('rating', '').strip()
    store_filter  = request.GET.get('store', '').strip()

    stores  = Store_db.objects.filter(service_centre=sc)
    base_qs = ServiceOrderReview_db.objects.filter(
        order__store__service_centre=sc
    ).select_related('customer', 'order', 'order__store', 'order_item__service',
                     'order_item__service__category')

    if tab == 'hidden':
        qs = base_qs.filter(status='hidden')
    elif tab == 'pending':
        qs = base_qs.filter(status='pending')
    else:
        tab = 'active'
        qs  = base_qs.filter(status='active')

    if store_filter and store_filter.isdigit():
        qs = qs.filter(order__store_id=int(store_filter))

    if search:
        qs = qs.filter(
            Q(customer__customer_name__icontains=search) |
            Q(order__order_id__icontains=search)         |
            Q(order__product_type__icontains=search)     |
            Q(order__store__store_name__icontains=search)|
            Q(review_text__icontains=search)
        )

    if rating_filter == '3below':
        qs = qs.filter(rating__lte=3)
    elif rating_filter and rating_filter.isdigit():
        qs = qs.filter(rating=int(rating_filter))

    qs = qs.order_by('-created_at')

    total_reviews   = base_qs.count()
    avg_rating      = round(base_qs.aggregate(a=Avg('rating'))['a'] or 0, 1)
    five_star       = base_qs.filter(rating=5).count()
    hidden_count    = base_qs.filter(status='hidden').count()
    pending_count   = base_qs.filter(status='pending').count()
    published_count = base_qs.filter(status='active').count()

    star5 = base_qs.filter(rating=5).count()
    star4 = base_qs.filter(rating=4).count()
    star3 = base_qs.filter(rating=3).count()
    star2 = base_qs.filter(rating=2).count()
    star1 = base_qs.filter(rating=1).count()

    paginator = Paginator(qs, 15)
    page_obj  = paginator.get_page(request.GET.get('page'))

    return render(request, 'servicecentre/sc_reviews.html', {
        'reviews':         page_obj,
        'page_obj':        page_obj,
        'tab':             tab,
        'search':          search,
        'rating_filter':   rating_filter,
        'store_filter':    store_filter,
        'stores':          stores,
        'total_reviews':   total_reviews,
        'avg_rating':      avg_rating,
        'five_star':       five_star,
        'hidden_count':    hidden_count,
        'pending_count':   pending_count,
        'published_count': published_count,
        'star5': star5, 'star4': star4, 'star3': star3,
        'star2': star2, 'star1': star1,
    })


@sc_login_required
def sc_review_detail(request, review_id):
    sc_id = request.session.get('sc_id')
    sc    = ServiceCentre_db.objects.get(id=sc_id)

    review = get_object_or_404(
        ServiceOrderReview_db.objects.select_related(
            'customer', 'order', 'order__store',
            'order_item__service', 'order_item__service__category'
        ),
        id=review_id,
        order__store__service_centre=sc
    )

    other_reviews = ServiceOrderReview_db.objects.filter(
        customer=review.customer,
        order__store__service_centre=sc,
    ).exclude(id=review.id).select_related(
        'order', 'order__store', 'order_item__service'
    ).order_by('-created_at')

    all_orders = ServiceOrder_db.objects.filter(
        customer=review.customer,
        store__service_centre=sc,
    ).order_by('-created_at')

    return render(request, 'servicecentre/sc_review_detail.html', {
        'review':        review,
        'other_reviews': other_reviews,
        'all_orders':    all_orders,
    })


@sc_login_required
def sc_service_report(request):
    

    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)

    search    = request.GET.get('search',    '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to',   '').strip()

    items_qs = ServiceOrderItem_db.objects.filter(
        Q(order__store__in=stores) |
        Q(order__collection_point__in=cps),
        service__isnull=False,
    ).exclude(
        order__payment_status='Refunded'
    ).exclude(
        order__order_status='Cancelled'
    ).distinct()

    if date_from:
        items_qs = items_qs.filter(order__created_at__date__gte=date_from)
    if date_to:
        items_qs = items_qs.filter(order__created_at__date__lte=date_to)
    if search:
        items_qs = items_qs.filter(
            Q(service__service_name__icontains=search) |
            Q(service__category__category_name__icontains=search)
        )

    items = list(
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
        .order_by('-total_revenue')
    )

    total_revenue  = sum(i['total_revenue'] or Decimal('0') for i in items)
    total_orders   = sum(i['total_orders']                  for i in items)
    total_services = len(items)

    return render(request, 'servicecentre/sc_service_report.html', {
        'sc':             sc,
        'items':          items,
        'total_revenue':  total_revenue,
        'total_orders':   total_orders,
        'total_services': total_services,
        'date_from':      date_from,
        'date_to':        date_to,
        'search':         search,
    })


def delivery_indiapost(request, order_id):

    order = (
        ServiceOrder_db.objects
        .select_related(
            'customer',
            'store__service_centre'
        )
        .filter(order_id=order_id)
        .first()
    )

    if not order:
        raise Http404("Order not found")

    service_centre = order.store.service_centre if order.store else None

    context = {
        'order': order,
        'service_centre': service_centre,
    }

    return render(
        request,
        'delivery_indiapost.html',
        context
    )    



# Category
@sc_login_required
def sc_categories(request):
    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    if request.method == 'POST':
        action = request.POST.get('action')

        # ADD CATEGORY
        if action == 'add':
            category_name = request.POST.get('category_name', '').strip()
            description = request.POST.get('description', '').strip()
            status = request.POST.get('status', 'active')

            if not category_name:
                messages.error(request, 'Category name is required.')
            else:
                import uuid

                category = ProductCategory_db.objects.create(
                    category_name=category_name,
                    category_code=f'TEMP-{uuid.uuid4().hex}',
                    description=description,
                    status=status,
                    created_by='service_centre',
                    service_centre=sc
                )
                category.category_code = f'C{category.id:03d}S{sc.id}'
                category.save(update_fields=['category_code'])

                messages.success(request, 'Category added successfully.')

        # EDIT CATEGORY
        elif action == 'edit':
            category_id = request.POST.get('category_id')

            category = get_object_or_404(
                ProductCategory_db,
                id=category_id,
                created_by='service_centre'
            )

            category_name = request.POST.get('category_name', '').strip()
            description = request.POST.get('description', '').strip()
            status = request.POST.get('status', 'active')

            if not category_name:
                messages.error(request, 'Category name is required.')
            else:
                category.category_name = category_name
                category.description = description
                category.status = status
                category.save()

                messages.success(request, 'Category updated successfully.')

        # DELETE CATEGORY
        elif action == 'delete':
            category_id = request.POST.get('category_id')

            category = get_object_or_404(
                ProductCategory_db,
                id=category_id,
                created_by='service_centre'
            )

            try:
                category.delete()
                messages.success(request, 'Category deleted successfully.')
            except ProtectedError:
                messages.error(
                    request,
                    'This category cannot be deleted because products are linked to it.'
                )

        return redirect('sc_categories')

    # CATEGORY LIST - SERVICE CENTRE ONLY
    categories = ProductCategory_db.objects.filter(
        created_by='service_centre'
    ).order_by('-created_at')

    return render(request, 'servicecentre/sc_categories.html', {
        'sc': sc,
        'categories': categories,
    })


# Products

# Products
@sc_login_required
def sc_all_products(request):
    from decimal import Decimal, InvalidOperation

    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    if request.method == 'POST':
        action = request.POST.get('action')

        # ADD PRODUCT
        if action == 'add':
            name = request.POST.get('name', '').strip()
            description = request.POST.get('description', '').strip()
            color = request.POST.get('color', '').strip()
            size = request.POST.get('size', '').strip()
            stock_value = request.POST.get('stock', '0').strip()
            price_value = request.POST.get('price', '0').strip()
            category_id = request.POST.get('category')

            category = ProductCategory_db.objects.filter(
                id=category_id,
                status='active',
                created_by='service_centre'
            ).first()

            try:
                stock = int(stock_value)
                price = Decimal(price_value)

                if stock < 0 or price < 0:
                    raise ValueError

                if not name or not category:
                    messages.error(
                        request,
                        'Product name and category are required.'
                    )
                else:
                    Product_db.objects.create(
                        name=name,
                        description=description,
                        image=request.FILES.get('image'),
                        color=color,
                        size=size,
                        stock=stock,
                        price=price,
                        category=category,
                        created_by='service_centre',
                        service_centre=sc
                    )

                    messages.success(request, 'Product added successfully.')

            except (ValueError, InvalidOperation):
                messages.error(
                    request,
                    'Please enter a valid stock and price.'
                )

        # EDIT PRODUCT
        elif action == 'edit':
            product_id = request.POST.get('product_id')

            product = get_object_or_404(
                Product_db,
                id=product_id,
                created_by='service_centre'
            )

            name = request.POST.get('name', '').strip()
            description = request.POST.get('description', '').strip()
            color = request.POST.get('color', '').strip()
            size = request.POST.get('size', '').strip()
            stock_value = request.POST.get('stock', '0').strip()
            price_value = request.POST.get('price', '0').strip()
            category_id = request.POST.get('category')

            category = ProductCategory_db.objects.filter(
                id=category_id,
                status='active',
                created_by='service_centre'
            ).first()

            try:
                stock = int(stock_value)
                price = Decimal(price_value)

                if stock < 0 or price < 0:
                    raise ValueError

                if not name or not category:
                    messages.error(
                        request,
                        'Product name and category are required.'
                    )
                else:
                    product.name = name
                    product.description = description
                    product.color = color
                    product.size = size
                    product.stock = stock
                    product.price = price
                    product.category = category

                    if request.FILES.get('image'):
                        product.image = request.FILES['image']

                    product.save()

                    messages.success(request, 'Product updated successfully.')

            except (ValueError, InvalidOperation):
                messages.error(
                    request,
                    'Please enter a valid stock and price.'
                )

        # DELETE PRODUCT
        elif action == 'delete':
            product_id = request.POST.get('product_id')

            product = get_object_or_404(
                Product_db,
                id=product_id,
                created_by='service_centre'
            )

            product.delete()
            messages.success(request, 'Product deleted successfully.')

        return redirect('sc_all_products')

    # PRODUCTS - SERVICE CENTRE ONLY
    products = Product_db.objects.select_related(
        'category'
    ).filter(
        created_by='service_centre'
    ).order_by('-created_at')

    categories = ProductCategory_db.objects.filter(
        status='active',
        created_by='service_centre'
    ).order_by('category_name')

    return render(request, 'servicecentre/sc_all_products.html', {
        'sc': sc,
        'products': products,
        'categories': categories,
    })


# Product detail
@sc_login_required
def sc_product_detail(request, pk):

    sc = get_sc(request)

    if not sc:
        return redirect('sc_login')

    product = get_object_or_404(
        Product_db.objects.select_related('category'),
        pk=pk
    )

    # All orders where this product was added
    product_order_history = (
        ExtraCharge_db.objects
        .filter(
            product=product,
            order__isnull=False
        )
        .select_related(
            'order',
            'order__customer'
        )
        .order_by('-created_at')
    )

    # Product usage summary
    from django.db.models import Sum, Count

    product_summary = product_order_history.aggregate(
        total_quantity=Sum('quantity'),
        total_revenue=Sum('amount'),
        total_orders=Count('order', distinct=True)
    )

    total_quantity = product_summary['total_quantity'] or 0
    total_revenue = product_summary['total_revenue'] or Decimal('0.00')
    total_orders = product_summary['total_orders'] or 0

    return render(
        request,
        'servicecentre/sc_product_detail.html',
        {
            'sc': sc,
            'product': product,
            'product_order_history': product_order_history,
            'total_quantity': total_quantity,
            'total_revenue': total_revenue,
            'total_orders': total_orders,
        }
    ) 

@sc_login_required
def sc_product_reports(request):

    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)

    search = request.GET.get('search', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    order_type = request.GET.get('order_type', '').strip()

    # SERVICE CENTRE STORE AND CP PRODUCT EXTRA CHARGES
    product_charges = ExtraCharge_db.objects.filter(
        Q(order__store__in=stores) |
        Q(order__collection_point__in=cps),
        product__isnull=False
    ).exclude(
        order__payment_status='Refunded'
    ).exclude(
        order__order_status='Cancelled'
    ).select_related(
        'product',
        'order',
        'order__store',
        'order__collection_point'
    ).distinct()

    # DATE FILTER
    if date_from:
        product_charges = product_charges.filter(
            created_at__date__gte=date_from
        )

    if date_to:
        product_charges = product_charges.filter(
            created_at__date__lte=date_to
        )

    # STORE / COLLECTION POINT FILTER
    if order_type in ['store', 'collection_point']:
        product_charges = product_charges.filter(
            order__order_type=order_type
        )

    # SEARCH FILTER
    if search:
        product_charges = product_charges.filter(
            Q(product_name__icontains=search) |
            Q(product__name__icontains=search) |
            Q(order__order_id__icontains=search)
        )

    # KPI CALCULATIONS
    summary = product_charges.aggregate(
        total_products_sold=Sum('quantity'),
        total_product_orders=Count('order', distinct=True),
        total_revenue_collected=Sum(
            'amount',
            filter=Q(payment_status='Paid')
        ),
        pending_amount=Sum(
            'amount',
            filter=Q(payment_status='Pending')
        )
    )

    total_products_sold = summary['total_products_sold'] or 0
    total_product_orders = summary['total_product_orders'] or 0

    total_revenue_collected = (
        summary['total_revenue_collected'] or Decimal('0.00')
    )

    pending_amount = (
        summary['pending_amount'] or Decimal('0.00')
    )

    # TABLE DATA
    items = product_charges.order_by('-created_at')

    return render(
        request,
        'servicecentre/sc_product_reports.html',
        {
            'sc': sc,
            'items': items,

            'total_products_sold': total_products_sold,
            'total_product_orders': total_product_orders,
            'total_revenue_collected': total_revenue_collected,
            'pending_amount': pending_amount,

            'date_from': date_from,
            'date_to': date_to,
            'search': search,
            'order_type': order_type,
        }
    )
