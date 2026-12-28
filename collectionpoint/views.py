from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from urllib.parse import urlparse, parse_qs
from django.db.models import Sum
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from app.utils import log_activity
from app.models import *
from decimal import Decimal, ROUND_HALF_UP
import json, hmac, hashlib

try:
    import razorpay
    RAZORPAY_AVAILABLE = True
except ImportError:
    RAZORPAY_AVAILABLE = False


# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────

RAZORPAY_FEE_RATE = settings.RAZORPAY_FEE_RATE
RAZORPAY_GST_RATE = settings.RAZORPAY_GST_RATE
# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def get_cp_from_code(cp_code):
    return CollectionPoint_db.objects.filter(
        collection_point_code=cp_code, is_active=True, status='active'
    ).first()


def get_razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
    try:
        msg      = f'{rz_order_id}|{rz_payment_id}'.encode()
        expected = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode(), msg, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, rz_signature)
    except Exception:
        return False


def calculate_razorpay_fee(base_amount):
    amount      = Decimal(str(base_amount))
    fee         = (amount * RAZORPAY_FEE_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    gst_on_fee  = (fee * RAZORPAY_GST_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    grand_total = (amount + fee + gst_on_fee).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return fee, gst_on_fee, grand_total

def calculate_business_gst(base_amount):
    base_amount = Decimal(str(base_amount)).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP
    )

    gst_settings = GSTSettings.objects.first()

    gst_amount = Decimal('0.00')
    grand_total = base_amount
    gst_rate = Decimal('0.00')

    if gst_settings and gst_settings.gst_enabled:
        gst_rate = Decimal(str(gst_settings.default_gst_rate))

        if gst_settings.price_includes_gst:
            gst_amount = (
                base_amount * gst_rate /
                (Decimal('100') + gst_rate)
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            grand_total = base_amount

        else:
            gst_amount = (
                base_amount * gst_rate / Decimal('100')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            grand_total = base_amount + gst_amount

    return gst_rate, gst_amount, grand_total
# ─────────────────────────────────────────────────────────────────────────────
# 1. CP QR LANDING PAGE
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_landing(request, cp_code):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})
    return render(request, 'cp/cp_qr_landing.html', {'cp': cp, 'cp_code': cp_code})


# ─────────────────────────────────────────────────────────────────────────────
# 2. AJAX TAG LOOKUP
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_tag_lookup(request, cp_code):
    try:
        cp = get_cp_from_code(cp_code)
        if not cp:
            return JsonResponse({'status': 'error', 'message': 'Invalid collection point.'})

        raw = request.GET.get('tag', '').strip()
        if not raw:
            return JsonResponse({'status': 'error', 'message': 'No tag scanned.'})

        tag_code = raw
        if raw.startswith('http://') or raw.startswith('https://'):
            try:
                parsed    = urlparse(raw)
                qs_params = parse_qs(parsed.query)
                if 'barcode' in qs_params:
                    tag_code = qs_params['barcode'][0]
                else:
                    parts    = [p for p in parsed.path.split('/') if p]
                    tag_code = parts[-1] if parts else raw
            except Exception:
                tag_code = raw

        scanner = Scanner_db.objects.select_related('current_order').filter(
            scanner_label=tag_code
        ).first()

        if not scanner:
            return JsonResponse({'status': 'not_found', 'message': f'Tag "{tag_code}" not found.', 'tag': tag_code})

        if scanner.current_order:
            order = scanner.current_order
            return JsonResponse({
                'status':       'has_order',
                'order_id':     order.order_id,
                'customer':     order.customer.customer_name,
                'redirect_url': f'/cp-scan/{cp_code}/order/{order.pk}/edit/',
            })

        return JsonResponse({
            'status':       'available',
            'tag':          tag_code,
            'redirect_url': f'/cp-scan/{cp_code}/order/new/?tag={tag_code}',
        })

    except Exception as e:
        return JsonResponse({'status': 'error', 'message': f'Server error: {str(e)}'})


# ─────────────────────────────────────────────────────────────────────────────
# 3. CUSTOMER PHONE LOOKUP (AJAX)
# ─────────────────────────────────────────────────────────────────────────────

def cp_customer_lookup(request):
    phone = request.GET.get('phone', '').strip()
    if len(phone) != 10 or not phone.isdigit():
        return JsonResponse({'found': False})

    customer = Customer_db.objects.filter(phone=phone).order_by('-created_at').first()
    if not customer:
        return JsonResponse({'found': False})

    order_count = ServiceOrder_db.objects.filter(customer=customer).count()

    # Get last order for delivery prefill
    last_order = ServiceOrder_db.objects.filter(
        customer=customer
    ).order_by('-created_at').first()

    return JsonResponse({
        'found':            True,
        'customer_name':    customer.customer_name,
        'email':            customer.email or '',
        'address':          customer.address or '',
        'order_count':      order_count,
        'delivery_city':    last_order.delivery_city    if last_order else '',
        'delivery_pincode': last_order.delivery_pincode if last_order else '',
        'delivery_address': last_order.delivery_address if last_order else '',
        'delivery_type':    last_order.delivery_type    if last_order else 'store',
    })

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
# ─────────────────────────────────────────────────────────────────────────────
# 4. RAZORPAY CREATE ORDER (AJAX)
# ─────────────────────────────────────────────────────────────────────────────

@csrf_exempt
def cp_scan_payment_create(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required.'}, status=405)

    try:
        data = json.loads(request.body)

        service_ids = data.get('service_ids', [])

        if not service_ids:
            return JsonResponse({
                'error': 'Please select at least one service.'
            }, status=400)

        try:
            submitted_ids = {int(s) for s in service_ids}
        except (ValueError, TypeError):
            return JsonResponse({
                'error': 'Invalid service selection.'
            }, status=400)

        selected_services = Service_db.objects.filter(
            id__in=submitted_ids,
            status=True
        )

        valid_ids = set(
            selected_services.values_list('id', flat=True)
        )

        if valid_ids != submitted_ids:
            return JsonResponse({
                'error': 'Invalid service selection.'
            }, status=400)

        services_subtotal = sum(
            (
                Decimal(str(service.service_price))
                for service in selected_services
            ),
            Decimal('0.00')
        )

        # Delivery charge received from the order form
        try:
            delivery_charge = Decimal(
                str(data.get('delivery_charge', '0') or '0')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )
        except Exception:
            return JsonResponse({
                'error': 'Invalid delivery charge.'
            }, status=400)

        if delivery_charge < 0:
            return JsonResponse({
                'error': 'Invalid delivery charge.'
            }, status=400)

        coupon_code = data.get(
            'coupon_code', ''
        ).strip().upper()

        delivery_type = data.get(
            'delivery_type', 'store'
        )

        coupon, discount_amount, coupon_error = validate_cp_coupon(
            coupon_code=coupon_code,
            services_subtotal=services_subtotal,
            selected_services=selected_services,
            delivery_type=delivery_type
        )

        if coupon_error:
            return JsonResponse({
                'error': coupon_error
            }, status=400)

        discounted_subtotal = (
            services_subtotal - discount_amount
        )

        base_total = (
            discounted_subtotal + delivery_charge
        )

        # Business GST
        gst_rate, gst_amount, grand_total = calculate_business_gst(
            base_total
        )

        amount_paise = int(
            (grand_total * 100).quantize(
                Decimal('1'),
                rounding=ROUND_HALF_UP
            )
        )

        if amount_paise <= 0:
            return JsonResponse({
                'error': 'Amount must be greater than zero.'
            }, status=400)

        client = get_razorpay_client()

        rz_order = client.order.create({
            'amount': amount_paise,
            'currency': 'INR',
            'receipt': 'cp_new_order',
            'payment_capture': 1,
        })

        return JsonResponse({
            'id': rz_order['id'],
            'amount': rz_order['amount'],
            'currency': rz_order['currency'],
            'key': settings.RAZORPAY_KEY_ID,

            'services_subtotal': str(services_subtotal),
            'delivery_charge': str(delivery_charge),
            'base_total': str(base_total),
            'coupon_code': coupon.code if coupon else '',
            'discount_amount': str(discount_amount),
            'discounted_subtotal': str(discounted_subtotal),

            'gst_rate': str(gst_rate),
            'gst_amount': str(gst_amount),
            'grand_total': str(grand_total),
        })

    except Exception as e:
        return JsonResponse({
            'error': str(e)
        }, status=500)


# ─────────────────────────────────────────────────────────────────────────────
# 5. NEW ORDER
# ─────────────────────────────────────────────────────────────────────────────
def cp_qr_new_order(request, cp_code):
    cp = get_cp_from_code(cp_code)

    if not cp:
        return render(
            request,
            'cp/cp_qr_invalid.html',
            {'cp_code': cp_code}
        )

    store = cp.store

    services = (
        Service_db.objects
        .filter(status=True)
        .select_related('category')
    )

    categories = (
        Category_db.objects
        .filter(status='active')
        .order_by('category_name')
    )
    coupons = DiscountCoupon_db.objects.filter(
        status='active',
        is_visible=True
    )

    tag_code = (
        request.GET.get('tag', '').strip()
        or request.POST.get('tag_code', '').strip()
    )

    if request.method == 'POST':

        validate_only = request.POST.get('validate_only') == '1'

        customer_name = request.POST.get(
            'customer_name', ''
        ).strip()

        phone = request.POST.get(
            'phone', ''
        ).strip()

        email = (
            request.POST.get('email', '').strip()
            or None
        )

        address = (
            request.POST.get('address', '').strip()
            or None
        )

        product_type = request.POST.get(
            'product_type', ''
        ).strip()

        product_brand = (
            request.POST.get('product_brand', '').strip()
            or None
        )

        product_color = (
            request.POST.get('product_color', '').strip()
            or None
        )

        product_condition = (
            request.POST.get('product_condition', '').strip()
            or None
        )

        service_ids = request.POST.getlist('service_id')

        coupon_code = request.POST.get(
            'coupon_code', ''
        ).strip().upper()

        special_instructions = (
            request.POST.get(
                'special_instructions', ''
            ).strip()
            or None
        )

        delivery_type = request.POST.get(
            'delivery_type',
            'store'
        ).strip()

        delivery_city = (
            request.POST.get(
                'delivery_city', ''
            ).strip()
            or None
        )

        delivery_address = (
            request.POST.get(
                'delivery_address', ''
            ).strip()
            or None
        )

        delivery_pincode = (
            request.POST.get(
                'delivery_pincode', ''
            ).strip()
            or None
        )

        tag_code_post = request.POST.get(
            'tag_code',
            ''
        ).strip()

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

        payment_done = (
            request.POST.get(
                'hid_payment_done',
                '0'
            ) == '1'
        )

        payment_type_p = (
            request.POST.get(
                'hid_payment_type',
                'full'
            ).strip()
        )

        if payment_type_p not in ['full', 'advance']:
            payment_type_p = 'full'

        advance_amount = request.POST.get(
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

        try:
            delivery_charge = Decimal(
                str(
                    round(
                        float(
                            request.POST.get(
                                'delivery_charge',
                                '150'
                            ) or '150'
                        ),
                        2
                    )
                )
            )
        except (ValueError, TypeError):
            delivery_charge = Decimal('150.00')

        errors = []

        if not customer_name:
            errors.append(
                'Customer name is required.'
            )

        if not phone:
            errors.append(
                'Phone number is required.'
            )

        if not product_type:
            errors.append(
                'Category is required.'
            )

        if not service_ids:
            errors.append(
                'Please select at least one service.'
            )

        if delivery_type == 'home' and not delivery_address:
            errors.append(
                'Delivery address is required for home delivery.'
            )

        if (
            payment_method == 'online'
            and not payment_done
            and not validate_only
        ):
            errors.append(
                'Online payment is required before placing the order.'
            )

        form_context = {
            'cp': cp,
            'cp_code': cp_code,
            'store': store,
            'services': services,
            'categories': categories,
            'coupons': coupons,
            'form_data': request.POST,
            'selected_service_ids': [
                int(s)
                for s in service_ids
                if s.isdigit()
            ],
            'tag_code': tag_code_post,
            'razorpay_key': settings.RAZORPAY_KEY_ID,
        }

        if errors:

            if validate_only:
                return JsonResponse({
                    'valid': False,
                    'errors': errors
                }, status=400)

            for error in errors:
                messages.error(request, error)

            return render(
                request,
                'cp/cp_qr_new_order.html',
                form_context
            )

        # =========================================
        # VALIDATION ONLY - BEFORE RAZORPAY
        # =========================================
        if validate_only:

            validation_errors = []

            validation_store = store

            if not validation_store:
                validation_store = (
                    Store_db.objects.filter(
                        service_centre=cp.service_centre,
                        status='active'
                    ).first()
                    if cp.service_centre else None
                )

            if not validation_store:
                validation_errors.append(
                    'This collection point has no linked store '
                    'or service centre. Please contact admin.'
                )

            try:
                submitted_ids = {
                    int(service_id)
                    for service_id in service_ids
                }
            except (ValueError, TypeError):
                submitted_ids = set()
                validation_errors.append(
                    'Invalid service selection.'
                )

            selected_services = Service_db.objects.filter(
                id__in=submitted_ids,
                status=True
            )

            valid_ids = set(
                selected_services.values_list(
                    'id', flat=True
                )
            )

            if not valid_ids or valid_ids != submitted_ids:
                validation_errors.append(
                    'Please select valid services.'
                )
            discount_amount = Decimal('0.00')
            validated_coupon = None    

            # COUPON VALIDATION
            if not validation_errors and coupon_code:

                services_subtotal = sum(
                    (
                        Decimal(str(service.service_price))
                        for service in selected_services
                    ),
                    Decimal('0.00')
                )

                coupon, discount_amount, coupon_error = validate_cp_coupon(
                    coupon_code=coupon_code,
                    services_subtotal=services_subtotal,
                    selected_services=selected_services,
                    delivery_type=delivery_type
                )

                if coupon_error:
                    validation_errors.append(coupon_error)

                elif coupon:

                    validated_coupon = coupon

                    customer = Customer_db.objects.filter(
                        store=validation_store,
                        phone=phone
                    ).first()

                    if customer:

                        customer_error = validate_coupon_customer(
                            coupon,
                            customer
                        )

                        if customer_error:
                            validation_errors.append(customer_error)

                    else:

                        if coupon.customer_type == 'existing':
                            validation_errors.append(
                                'Coupon is only for existing customers.'
                            )

                        if coupon.specific_customers.exists():
                            validation_errors.append(
                                'Coupon is not available for this customer.'
                            )

            if validation_errors:
                return JsonResponse({
                    'valid': False,
                    'errors': validation_errors
                }, status=400)

            return JsonResponse({
                'valid': True,
                'message': 'Validation successful.',
                'coupon_code': validated_coupon.code if validated_coupon else '',
                'discount_amount': str(discount_amount),
            })

        if payment_method == 'online':

            if not razorpay_order_id:
                messages.error(
                    request,
                    'Razorpay order ID is missing.'
                )

                return render(
                    request,
                    'cp/cp_qr_new_order.html',
                    form_context
                )

            if not razorpay_payment_id:
                messages.error(
                    request,
                    'Razorpay payment ID is missing.'
                )

                return render(
                    request,
                    'cp/cp_qr_new_order.html',
                    form_context
                )

            if not razorpay_signature:
                messages.error(
                    request,
                    'Razorpay payment signature is missing.'
                )

                return render(
                    request,
                    'cp/cp_qr_new_order.html',
                    form_context
                )

            if not verify_razorpay_signature(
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
                    'cp/cp_qr_new_order.html',
                    form_context
                )

        if store:

            customer, _ = Customer_db.objects.get_or_create(
                store=store,
                phone=phone,
                defaults={
                    'customer_name': customer_name,
                    'email': email,
                    'address': address,
                }
            )

        else:

            fallback_store = (
                Store_db.objects
                .filter(
                    service_centre=cp.service_centre,
                    status='active'
                )
                .first()
                if cp.service_centre
                else None
            )

            if not fallback_store:

                messages.error(
                    request,
                    'This collection point has no linked store '
                    'or service centre. Please contact admin.'
                )

                return render(
                    request,
                    'cp/cp_qr_new_order.html',
                    {
                        'cp': cp,
                        'cp_code': cp_code,
                        'store': None,
                        'services': services,
                        'categories': categories,
                        'coupons': coupons,
                        'tag_code': tag_code_post,
                        'razorpay_key': settings.RAZORPAY_KEY_ID,
                    }
                )

            customer, _ = Customer_db.objects.get_or_create(
                store=fallback_store,
                phone=phone,
                defaults={
                    'customer_name': customer_name,
                    'email': email,
                    'address': address,
                }
            )

            store = fallback_store

        customer.customer_name = customer_name
        customer.phone = phone

        if email:
            customer.email = email

        if address:
            customer.address = address

        customer.save()

        selected_services = (
            Service_db.objects
            .filter(
                id__in=service_ids,
                status=True
            )
            .select_related('category')
        )

        # Validate all submitted service IDs
        valid_service_ids = set(
            selected_services.values_list('id', flat=True)
        )

        submitted_service_ids = set()

        try:
            submitted_service_ids = {
                int(service_id)
                for service_id in service_ids
            }
        except (ValueError, TypeError):
            submitted_service_ids = set()

        if (
            not selected_services.exists()
            or valid_service_ids != submitted_service_ids
        ):

            messages.error(
                request,
                'Please select valid services.'
            )

            return render(
                request,
                'cp/cp_qr_new_order.html',
                form_context
            )

        services_subtotal = sum(
            (
                Decimal(str(service.service_price))
                for service in selected_services
            ),
            Decimal('0.00')
        )

        coupon, discount_amount, coupon_error = validate_cp_coupon(
            coupon_code=coupon_code,
            services_subtotal=services_subtotal,
            selected_services=selected_services,
            delivery_type=delivery_type
        )

        if not coupon_error and coupon:
            coupon_error = validate_coupon_customer(
                coupon,
                customer
            )

        if coupon_error:
            messages.error(request, coupon_error)

            return render(
                request,
                'cp/cp_qr_new_order.html',
                form_context
            )

        discounted_subtotal = (
            services_subtotal - discount_amount
        )

        base_total = (
            discounted_subtotal + delivery_charge
        )

        # =========================================
        # COLLECTION POINT - NO GATEWAY FEE / GST
        # =========================================

        rz_fee = Decimal('0.00')
        rz_gst = Decimal('0.00')

        gst_rate, business_gst_amount, grand_total = calculate_business_gst(
            base_total
        )

        paid_now = Decimal('0.00')

        if payment_method == 'online':

            try:
                paid_now = Decimal(
                    str(
                        round(
                            float(advance_amount or '0'),
                            2
                        )
                    )
                )
            except (ValueError, TypeError):
                paid_now = Decimal('0.00')

            if paid_now <= Decimal('0.00'):
                paid_now = grand_total

            paid_now = max(
                Decimal('0.00'),
                min(
                    paid_now,
                    grand_total
                )
            )

        if (
            payment_method == 'online'
            and payment_type_p == 'advance'
        ):

            min_advance = (
                grand_total * Decimal('0.50')
            ).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP
            )

            if paid_now < min_advance:

                messages.error(
                    request,
                    f'Advance payment must be at least '
                    f'₹{min_advance} '
                    f'(50% of ₹{grand_total}). '
                    f'You submitted ₹{paid_now}.'
                )

                return render(
                    request,
                    'cp/cp_qr_new_order.html',
                    form_context
                )

        if payment_method == 'online':

            if paid_now >= grand_total:
                payment_status = 'Paid'
                order_status = 'verified'

            elif paid_now > Decimal('0.00'):
                payment_status = 'Advance'
                order_status = 'verified'

            else:
                payment_status = 'Pending'
                order_status = 'Pending'

        else:

            payment_status = 'Pending'
            order_status = 'Pending'

        # =========================================
        # ADMIN COMMISSION
        # =========================================

        commission_percentage = Decimal(
            str(store.commission_percentage or 0)
        )

        commission_amount = (
            grand_total * commission_percentage / Decimal('100')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )    

        order = ServiceOrder_db.objects.create(
            store=store,
            customer=customer,
            collection_point=cp,
            order_type='collection_point',
            commission_percentage_snapshot=commission_percentage,
            commission_amount=commission_amount,
            coupon=coupon,
            subtotal_amount=services_subtotal,
            discount_amount=discount_amount,

            product_type=product_type,
            product_brand=product_brand,
            product_color=product_color,
            product_condition=product_condition,

            service=selected_services.first(),

            special_instructions=special_instructions,

            notes=(
                f'Services: ₹{services_subtotal} | '
                f'Delivery: ₹{delivery_charge} | '
                f'Business GST ({gst_rate}%): ₹{business_gst_amount} | '
                f'Gateway Fee: ₹{rz_fee} | '
                f'GST on Fee: ₹{rz_gst} | '
                f'Payment Method: {payment_method}'
            ),
            total_amount=grand_total,

            advance_amount=paid_now,
            paid_amount=paid_now,

            order_status=order_status,
            payment_status=payment_status,
            payment_method=payment_method,

            delivery_type=delivery_type,
            delivery_city=delivery_city,
            delivery_address=delivery_address,
            delivery_pincode=delivery_pincode,
            delivery_charge=delivery_charge,
        )
        if coupon:
            CouponUsage_db.objects.create(
                coupon=coupon,
                customer=customer,
                order=order,
                discount_amount=discount_amount
            )

        for service in selected_services:

            ServiceOrderItem_db.objects.create(
                order=order,
                service=service,
                price=service.service_price,
                quantity=1
            )

        if tag_code_post:

            sc_tag = (
                Scanner_db.objects
                .filter(
                    scanner_label=tag_code_post
                )
                .first()
            )

            if not sc_tag:

                sc_tag = Scanner_db.objects.create(
                    scanner_label=tag_code_post,
                    scanner_code=tag_code_post,
                    status='in_use',
                )

            if sc_tag.current_order is None:

                sc_tag.current_order = order
                sc_tag.status = 'in_use'
                sc_tag.save()

            order.scanner = sc_tag

            order.scanner_label_used = (
                sc_tag.scanner_label
            )

            order.scanner_code_used = (
                sc_tag.scanner_code
            )

            order.save()

        if payment_method == 'online':

            PaymentTransaction_db.objects.create(
                order=order,
                transaction_no=1,
                payment_type=payment_type_p,
                payment_method='upi',
                amount=paid_now,
                razorpay_payment_id=razorpay_payment_id,
                razorpay_order_id=razorpay_order_id,
                paid_by=customer_name,
            )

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

        service_names = ', '.join(
            service.get_service_name_display()
            for service in selected_services
        )

        if payment_method == 'online':

            if paid_now >= grand_total:

                payment_note = (
                    f'Payment: Online / UPI. '
                    f'Paid: ₹{paid_now}. '
                    f'Payment completed. '
                    f'Order approved for Service Centre.'
                )

            else:

                payment_note = (
                    f'Payment: Online / UPI. '
                    f'Advance paid: ₹{paid_now}. '
                    f'Balance: ₹{grand_total - paid_now}. '
                    f'Order approved for Service Centre.'
                )

        elif payment_method == 'cash_on_hand':

            payment_note = (
                f'Payment: Cash on Hand. '
                f'Pending: ₹{grand_total}. '
                f'Admin payment collection and approval required '
                f'before Service Centre processing.'
            )

        else:

            payment_note = (
                f'Payment: Cash on Delivery. '
                f'Pending: ₹{grand_total}. '
                f'Admin approval required before Service Centre processing.'
            )

        OrderStatusLog_db.objects.create(
            order=order,
            order_status=order_status,
            payment_status=payment_status,
            note=(
                f'Services: {service_names}. '
                f'{payment_note}'
            ),
            updated_by=cp.collection_point_name,
        )
        log_activity(
            actor_name=cp.collection_point_name,
            action="CREATE",
            module="Orders",
            source="CP",
            comment=(
                f"Order {order.order_id} created through "
                f"Collection Point {cp.collection_point_name}. "
                f"Total: ₹{grand_total}. "
                f"Payment Method: {payment_method}. "
                f"Payment Status: {payment_status}."
            )
        )
        if payment_method == 'online':

            if paid_now >= grand_total:

                messages.success(
                    request,
                    f'Order {order.order_id} created successfully. '
                    f'Online payment completed and order sent to Service Centre.'
                )

            else:

                messages.success(
                    request,
                    f'Order {order.order_id} created successfully. '
                    f'Online advance of ₹{paid_now} received. '
                    f'Order sent to Service Centre.'
                )

        elif payment_method == 'cash_on_hand':

            messages.success(
                request,
                f'Order {order.order_id} created successfully. '
                f'₹{grand_total} payment is pending Admin collection and approval.'
            )

        else:

            messages.success(
                request,
                f'Order {order.order_id} created successfully. '
                f'₹{grand_total} payment is pending Admin approval.'
            )

        return redirect(
            f'/cp-scan/{cp_code}/order/{order.pk}/success/'
        )

    return render(
        request,
        'cp/cp_qr_new_order.html',
        {
            'cp': cp,
            'cp_code': cp_code,
            'store': store,
            'services': services,
            'categories': categories,
            'coupons': coupons,
            'tag_code': tag_code,
            'razorpay_key': settings.RAZORPAY_KEY_ID,
        }
    )
# ─────────────────────────────────────────────────────────────────────────────
# 6. EDIT ORDER
# ─────────────────────────────────────────────────────────────────────────────

def cp_qr_edit_order(request, cp_code, pk):
    cp = get_cp_from_code(cp_code)
    if not cp:
        return render(request, 'cp/cp_qr_invalid.html', {'cp_code': cp_code})

    order = get_object_or_404(
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'service')
        .prefetch_related('items__service__category', 'media', 'transactions', 'status_logs'),
        pk=pk
    )

    # ✅ CP can only edit orders in Pending or Verified status
    # Once admin moves to Processing/Shipped/Delivered/Cancelled, CP cannot edit
    cp_editable_statuses = ('Pending', 'verified')
    if order.order_status not in cp_editable_statuses:
        return render(request, 'cp/cp_qr_edit_order.html', {
            'cp':          cp,
            'cp_code':     cp_code,
            'order':       order,
            'edit_blocked': True,
            'edit_blocked_reason': f'This order cannot be edited because it is currently "{order.get_order_status_display()}". Only Pending or Verified orders can be edited.',
        })

    services    = Service_db.objects.filter(status=True).select_related('category')
    categories  = Category_db.objects.filter(status='active').order_by('category_name')
    order_items = list(order.items.select_related('service', 'service__category'))
    current_service_ids = [item.service_id for item in order_items if item.service_id]

    total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    balance_due = max(order.grand_total - total_paid, Decimal('0'))

    if request.method == 'POST':
        # Double-check edit is still allowed (guard against direct POST)
        if order.order_status not in cp_editable_statuses:
            messages.error(request, f'Order cannot be edited — current status: {order.get_order_status_display()}.')
            return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

        payment_done  = request.POST.get('hid_payment_done', '0') == '1'
        rz_payment_id = request.POST.get('razorpay_payment_id', '').strip()
        rz_order_id   = request.POST.get('razorpay_order_id', '').strip()
        rz_signature  = request.POST.get('razorpay_signature', '').strip()
        skip_payment  = request.POST.get('hid_skip_payment', '0') == '1'

        # ── Update customer ───────────────────────────────────────────────────
        customer               = order.customer
        customer.customer_name = request.POST.get('customer_name', customer.customer_name).strip()
        customer.phone         = request.POST.get('phone', customer.phone).strip()
        customer.email         = request.POST.get('email', '').strip() or customer.email
        customer.address       = request.POST.get('address', '').strip() or customer.address
        customer.save()

        # ── Update basic order fields ─────────────────────────────────────────
        # ✅ Track if order was verified so we can reset and log it
        was_verified = order.order_status == 'verified'

        order.product_type         = request.POST.get('product_type', order.product_type).strip()
        order.product_brand        = request.POST.get('product_brand', '').strip() or None
        order.product_color        = request.POST.get('product_color', '').strip() or None
        order.product_condition    = request.POST.get('product_condition', '').strip() or None
        order.special_instructions = request.POST.get('special_instructions', '').strip() or None
        order.delivery_type        = request.POST.get('delivery_type', order.delivery_type)
        order.delivery_city        = request.POST.get('delivery_city', '').strip() or order.delivery_city
        order.delivery_address     = request.POST.get('delivery_address', '').strip() or None
        order.delivery_pincode     = request.POST.get('delivery_pincode', '').strip() or None
        order.delivery_charge      = Decimal('150.00')

        # ✅ Reset to Pending if admin had verified — details changed, needs re-verification
        if was_verified:
            order.order_status = 'Pending'

        # ── Update services & recalculate total with Razorpay fee ─────────────
        new_service_ids = request.POST.getlist('service_id')
        if new_service_ids:
            order.items.all().delete()
            new_services      = Service_db.objects.filter(id__in=new_service_ids)
            services_subtotal = sum(Decimal(str(s.service_price)) for s in new_services)
            base_total        = services_subtotal + order.delivery_charge
            rz_fee, rz_gst, grand_total = calculate_razorpay_fee(base_total)
            order.total_amount = grand_total
            order.service      = new_services.first()
            order.notes        = (
                f'Services: ₹{services_subtotal} | Delivery: ₹{order.delivery_charge} | '
                f'Gateway Fee (2%): ₹{rz_fee} | GST on Fee (18%): ₹{rz_gst}'
            )
            for svc in new_services:
                ServiceOrderItem_db.objects.create(
                    order=order, service=svc, price=svc.service_price, quantity=1
                )
        else:
            existing_subtotal = order.items.aggregate(t=Sum('price'))['t'] or Decimal('0')
            base_total        = existing_subtotal + order.delivery_charge
            rz_fee, rz_gst, grand_total = calculate_razorpay_fee(base_total)
            order.total_amount = grand_total
            order.notes        = (
                f'Services: ₹{existing_subtotal} | Delivery: ₹{order.delivery_charge} | '
                f'Gateway Fee (2%): ₹{rz_fee} | GST on Fee (18%): ₹{rz_gst}'
            )

        # ── Handle full balance payment ───────────────────────────────────────
        note_payment = ''
        if not skip_payment and payment_done and rz_payment_id:
            if not verify_razorpay_signature(rz_order_id, rz_payment_id, rz_signature):
                messages.error(
                    request,
                    'Payment verification failed. Order details saved but payment not recorded.'
                )
            else:
                current_paid    = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
                current_balance = max(order.total_amount - current_paid, Decimal('0'))

                if current_balance > Decimal('0'):
                    txn_no = order.transactions.count() + 1
                    PaymentTransaction_db.objects.create(
                        order               = order,
                        transaction_no      = txn_no,
                        payment_type        = 'full',
                        payment_method      = 'upi',
                        amount              = current_balance,
                        razorpay_payment_id = rz_payment_id,
                        razorpay_order_id   = rz_order_id,
                        paid_by             = customer.customer_name,
                    )
                    note_payment = f' | Full balance ₹{current_balance} paid via Razorpay ({rz_payment_id})'

        # ── Recalculate payment status ────────────────────────────────────────
        new_total_paid = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
        new_balance    = max(order.total_amount - new_total_paid, Decimal('0'))

        if new_balance == Decimal('0'):
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
        elif new_total_paid > Decimal('0'):
            order.payment_status = 'Advance'
            order.advance_amount = new_total_paid

        # Recalculate commission using saved percentage
        order.commission_amount = (
            order.total_amount *
            order.commission_percentage_snapshot /
            Decimal('100')
        ).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP
        )    

        # ✅ Save including order_status (reset to Pending if was verified)
        order.save(update_fields=[
            'customer', 'product_type', 'product_brand', 'product_color',
            'product_condition', 'special_instructions', 'delivery_type',
            'delivery_city', 'delivery_address', 'delivery_pincode',
            'delivery_charge', 'total_amount', 'service', 'notes',
            'payment_status', 'advance_amount', 'order_status','commission_amount',
        ])

        # ── Media uploads ─────────────────────────────────────────────────────
        for f in request.FILES.getlist('photos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='photo')
        for f in request.FILES.getlist('videos'):
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type='video')

        reset_note = ' | Reset to Pending — order edited after verification.' if was_verified else ''

        # ✅ FIX: Use 'Order Edited' so timeline shows it distinctly
        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = 'Order Edited',
            payment_status = order.payment_status,
            note           = (
                f'Order updated via CP ({cp.collection_point_name}){note_payment}. '
                f'Total recalculated with gateway fee.{reset_note}'
            ),
            updated_by     = cp.collection_point_name,
        )
        log_activity(
            actor_name=cp.collection_point_name,
            action="UPDATE",
            module="Orders",
            source="CP",
            comment=(
                f"Order {order.order_id} updated through "
                f"Collection Point {cp.collection_point_name}. "
                f"Total: ₹{order.total_amount}. "
                f"Payment Status: {order.payment_status}."
            )
        )
        messages.success(request, f'Order {order.order_id} updated successfully!')
        return redirect(f'/cp-scan/{cp_code}/order/{order.pk}/success/')

    # ── GET ───────────────────────────────────────────────────────────────────
    return render(request, 'cp/cp_qr_edit_order.html', {
        'cp':                  cp,
        'cp_code':             cp_code,
        'order':               order,
        'order_items':         order_items,
        'current_service_ids': current_service_ids,
        'services':            services,
        'categories':          categories,
        'total_paid':          total_paid,
        'balance_due':         balance_due,
        'razorpay_key':        settings.RAZORPAY_KEY_ID,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 7. SUCCESS PAGE
# ─────────────────────────────────────────────────────────────────────────────


def cp_qr_success(request, cp_code, pk):
    cp = get_cp_from_code(cp_code)

    order = get_object_or_404(
        ServiceOrder_db.objects
        .select_related('customer', 'store')
        .prefetch_related('items__service', 'transactions'),
        pk=pk
    )

    # =========================================
    # AUTHORIZE CURRENT ORDER FOR TRACKING
    # =========================================
    authorized_orders = request.session.get(
        'authorized_order_ids',
        []
    )

    if order.order_id not in authorized_orders:
        authorized_orders.append(order.order_id)

    request.session['authorized_order_ids'] = authorized_orders
    request.session.modified = True

    # =========================================
    # PAYMENT DETAILS
    # =========================================
    total_paid = order.transactions.aggregate(
        t=Sum('amount')
    )['t'] or Decimal('0')

    balance_due = max(
        order.grand_total - total_paid,
        Decimal('0')
    )

    # =========================================
    # SUCCESS PAGE
    # =========================================
    return render(request, 'cp/cp_qr_success.html', {
        'cp': cp,
        'cp_code': cp_code,
        'order': order,
        'total_paid': total_paid,
        'balance_due': balance_due,
    })