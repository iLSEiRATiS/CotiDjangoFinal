from decimal import Decimal

from django.db import transaction
from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.models import Order, OrderItem
from products.models import StoreSettings
from .api_common import (
    _collect_product_images,
    build_invoice_pdf,
    resolve_discount_for_product,
    resolve_product,
    send_admin_order_email,
    send_invoice_email,
    serialize_order,
)
from .api_order_utils import (
    build_order_item_input,
    extract_base_product_id,
    is_product_item_available,
    normalize_order_item_attrs,
    resolve_current_product_price,
)


def _get_order_for_user(user, pk):
    order = Order.objects.prefetch_related("items__product").select_related("user").filter(pk=pk).first()
    if not order:
        return None, Response({"error": "Pedido no encontrado"}, status=status.HTTP_404_NOT_FOUND)
    if order.user_id != user.id and not user.is_staff:
        return None, Response({"error": "Sin permiso"}, status=status.HTTP_403_FORBIDDEN)
    return order, None


class CartValidateView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        raw_items = request.data.get("items") or []
        if not isinstance(raw_items, list):
            return Response({"error": "Formato de carrito invalido"}, status=status.HTTP_400_BAD_REQUEST)

        validated_items = []
        removed_items = []
        price_updated = False

        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            cart_item_id = raw.get("id")
            raw_prod_id = raw.get("productId") or raw.get("product_id") or raw.get("product") or raw.get("id") or raw.get("slug")
            resolved_id = extract_base_product_id(raw_prod_id)
            product = resolve_product(resolved_id)
            attrs = normalize_order_item_attrs(raw.get("attributes") or raw.get("atributos") or {})
            try:
                qty = max(1, int(raw.get("qty") or raw.get("cantidad") or 1))
            except (TypeError, ValueError):
                qty = 1

            available, reason, label = is_product_item_available(product, attrs)
            if not available:
                removed_items.append({
                    "id": cart_item_id,
                    "productId": str(product.id) if product else str(resolved_id or ""),
                    "name": (product.nombre if product else None) or raw.get("name") or raw.get("nombre") or "Producto",
                    "attributes": attrs,
                    "reason": reason,
                    "label": label,
                })
                continue

            current_price_dec = resolve_current_product_price(product, attrs, resolve_discount_for_product)
            current_price = float(current_price_dec)
            previous_price_raw = raw.get("price") if raw.get("price") is not None else raw.get("precio")
            try:
                previous_price = round(float(previous_price_raw), 2) if previous_price_raw is not None else None
            except (TypeError, ValueError):
                previous_price = None

            item_price_changed = previous_price is not None and abs(previous_price - current_price) > 0.009
            if item_price_changed:
                price_updated = True

            images = _collect_product_images(product, request)
            discount = resolve_discount_for_product(product)

            validated_items.append({
                "id": cart_item_id,
                "productId": str(product.id),
                "name": product.nombre,
                "price": current_price,
                "priceOriginal": float(product.precio),
                "previousPrice": previous_price,
                "priceChanged": item_price_changed,
                "qty": qty,
                "attributes": attrs,
                "imageUrl": images[0] if images else "",
                "discount": discount["meta"] if discount else None,
            })

        return Response({
            "items": validated_items,
            "removed": removed_items,
            "priceUpdated": price_updated,
            "hasChanges": bool(removed_items or price_updated),
        })


class OrderCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        raw_items = request.data.get("items") or []
        shipping = request.data.get("shipping") or {}
        note = (request.data.get("note") or request.data.get("nota") or "").strip()
        if len(note) > 1000:
            note = note[:1000]
        if not isinstance(shipping, dict):
            shipping = {}

        email = shipping.get("email") or request.user.email or ""
        phone = shipping.get("phone") or request.user.phone or ""
        missing = []
        if not (shipping.get("name") or request.user.name or request.user.username):
            missing.append("nombre")
        if not email:
            missing.append("email")
        if not phone:
            missing.append("telefono")
        if not shipping.get("address"):
            missing.append("direccion")
        if not shipping.get("city"):
            missing.append("ciudad")
        if not shipping.get("zip"):
            missing.append("cp")
        if missing:
            return Response({"error": f"Faltan datos obligatorios: {', '.join(missing)}"}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(raw_items, list) or not raw_items:
            return Response({"error": "Carrito vacio"}, status=status.HTTP_400_BAD_REQUEST)

        built_items = [
            build_order_item_input(
                raw,
                resolve_product,
                resolve_discount_fn=resolve_discount_for_product,
                force_current_price=True,
            )
            for raw in raw_items
            if isinstance(raw, dict)
        ]

        unavailable_items = [item for item in built_items if not item["available"]]
        if unavailable_items:
            removed_names = [item["name"] or item["base_name"] or "Producto" for item in unavailable_items]
            return Response(
                {
                    "error": f"Algunos productos de tu carrito están sin stock o no disponibles y deben retirarse: {', '.join(removed_names)}.",
                    "outOfStockItems": [
                        {
                            "productId": str(item["product"].id) if item["product"] else str(item.get("raw_product_id") or ""),
                            "name": item["name"] or item["base_name"] or "Producto",
                            "attributes": item["attrs"],
                            "reason": item["unavailable_reason"],
                            "label": item["unavailable_label"],
                        }
                        for item in unavailable_items
                    ],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        built_items = [item for item in built_items if item["name"] and item["product"] is not None]
        if not built_items:
            return Response({"error": "Carrito vacio"}, status=status.HTTP_400_BAD_REQUEST)

        total_amount = sum((item["price"] * item["qty"] for item in built_items), Decimal("0.00"))
        min_order_amount = StoreSettings.get_solo().min_order_amount
        if total_amount < min_order_amount:
            return Response(
                {"error": f"¡Ya casi terminás tu compra! El mínimo es de ${min_order_amount:,.2f}. Podés agregar algunos productos más para alcanzarlo. ¡Gracias!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            order = Order.objects.create(
                user=request.user,
                nombre=shipping.get("name") or request.user.name or request.user.username,
                email=email,
                direccion=shipping.get("address") or "",
                ciudad=shipping.get("city") or "",
                estado="",
                cp=shipping.get("zip") or "",
                telefono=phone,
                nota=note,
                status="created",
                envio=request.user.shipping_quote_amount or Decimal("0.00"),
                total=Decimal("0.00"),
            )
            for item in built_items:
                OrderItem.objects.create(
                    order=order,
                    product=item["product"],
                    product_name=item["name"],
                    cantidad=item["qty"],
                    precio_unitario=item["price"],
                    atributos=item.get("attrs") or {},
                )
            order.recalc_total()

        order = Order.objects.prefetch_related("items__product").select_related("user").get(pk=order.pk)
        try:
            send_invoice_email(order, request)
        except Exception:
            pass
        try:
            send_admin_order_email(order, request)
        except Exception:
            pass
        return Response({"order": serialize_order(order, request)}, status=status.HTTP_201_CREATED)


class MyOrdersView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = Order.objects.filter(user=request.user).prefetch_related("items__product").order_by("-creado_en")
        return Response({"orders": [serialize_order(o, request) for o in qs]})


class OrderDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        order, error_response = _get_order_for_user(request.user, pk)
        if error_response:
            return error_response
        return Response({"order": serialize_order(order, request)})


class OrderPdfView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        order, error_response = _get_order_for_user(request.user, pk)
        if error_response:
            return error_response
        pdf_bytes = build_invoice_pdf(order)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="pedido-{order.id}.pdf"'
        return resp


class OrderMarkPaidView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        order, error_response = _get_order_for_user(request.user, pk)
        if error_response:
            return error_response
        if order.status != "approved":
            return Response({"error": "Tu pedido aun no fue aprobado por el administrador"}, status=status.HTTP_400_BAD_REQUEST)
        order.status = "paid"
        order.save(update_fields=["status"])
        try:
            send_invoice_email(order, request)
        except Exception:
            pass
        return Response({"order": serialize_order(order, request)})
