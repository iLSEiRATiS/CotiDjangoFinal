from decimal import Decimal
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.forms.models import inlineformset_factory
from django.test import RequestFactory, TestCase

from orders.admin import (
    OrderAdmin,
    OrderItemAdminForm,
    OrderItemInline,
    PaidOrderAdmin,
    PendingDeliveryOrderAdmin,
    ReviewOrderAdmin,
)
from orders.models import Order, OrderItem, PaidOrder, PendingDeliveryOrder, ReviewOrder
from products.models import Product

User = get_user_model()


class OrderItemPriceUpdateTests(TestCase):
    def setUp(self):
        self.site = AdminSite()
        self.admin = OrderAdmin(Order, self.site)
        self.rf = RequestFactory()
        self.user = User.objects.create_superuser(
            username="adminuser",
            email="admin@test.com",
            password="password123",
        )
        self.product = Product.objects.create(
            user=self.user,
            nombre="Globo Estrella",
            precio=Decimal("500.00"),
            stock=20,
        )
        self.order = Order.objects.create(
            user=self.user,
            nombre="Juan Perez",
            email="juan@test.com",
            direccion="Calle 123",
            ciudad="Buenos Aires",
            total=Decimal("500.00"),
        )
        self.order_item = OrderItem.objects.create(
            order=self.order,
            product=self.product,
            product_name=self.product.nombre,
            cantidad=1,
            precio_unitario=Decimal("500.00"),
        )

    def test_order_item_inline_fields_for_admin_and_operator(self):
        inline = OrderItemInline(Order, self.site)
        req_admin = self.rf.get("/admin/orders/order/1/change/")
        req_admin.user = self.user

        fields_admin = inline.get_fields(req_admin, self.order)
        self.assertIn("actualizar_precio_producto", fields_admin)
        self.assertIn("precio_unitario", fields_admin)

        operator_user = User.objects.create_user(
            username="operator1",
            email="operator@test.com",
            password="password123",
            role="operator",
        )
        req_operator = self.rf.get("/admin/orders/order/1/change/")
        req_operator.user = operator_user

        fields_operator = inline.get_fields(req_operator, self.order)
        self.assertNotIn("actualizar_precio_producto", fields_operator)
        self.assertNotIn("precio_unitario", fields_operator)

    def test_save_formset_updates_product_price_when_checked(self):
        OrderItemFormSet = inlineformset_factory(
            Order,
            OrderItem,
            form=OrderItemAdminForm,
            fields=("product", "cantidad", "precio_unitario", "actualizar_precio_producto"),
            extra=0,
        )
        data = {
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(self.order_item.id),
            "items-0-product": str(self.product.id),
            "items-0-cantidad": "2",
            "items-0-precio_unitario": "750.00",
            "items-0-actualizar_precio_producto": "on",
        }
        formset = OrderItemFormSet(data, instance=self.order, prefix="items")
        self.assertTrue(formset.is_valid(), formset.errors)

        request = self.rf.post(f"/admin/orders/order/{self.order.id}/change/", data)
        request.user = self.user
        # Django messages support
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(request, "session", {})
        messages = FallbackStorage(request)
        setattr(request, "_messages", messages)

        self.admin.save_formset(request, None, formset, change=True)

        self.product.refresh_from_db()
        self.assertEqual(self.product.precio, Decimal("750.00"))

        self.order_item.refresh_from_db()
        self.assertEqual(self.order_item.precio_unitario, Decimal("750.00"))

    def test_save_formset_does_not_update_product_price_when_unchecked(self):
        OrderItemFormSet = inlineformset_factory(
            Order,
            OrderItem,
            form=OrderItemAdminForm,
            fields=("product", "cantidad", "precio_unitario", "actualizar_precio_producto"),
            extra=0,
        )
        data = {
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(self.order_item.id),
            "items-0-product": str(self.product.id),
            "items-0-cantidad": "2",
            "items-0-precio_unitario": "300.00",
            # Sin actualizar_precio_producto (descuento especial exclusivo para este pedido)
        }
        formset = OrderItemFormSet(data, instance=self.order, prefix="items")
        self.assertTrue(formset.is_valid(), formset.errors)

        request = self.rf.post(f"/admin/orders/order/{self.order.id}/change/", data)
        request.user = self.user
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(request, "session", {})
        messages = FallbackStorage(request)
        setattr(request, "_messages", messages)

        self.admin.save_formset(request, None, formset, change=True)

        self.product.refresh_from_db()
        # El precio original del producto en la tienda no debe cambiar
        self.assertEqual(self.product.precio, Decimal("500.00"))

        self.order_item.refresh_from_db()
        self.assertEqual(self.order_item.precio_unitario, Decimal("300.00"))

    def test_save_formset_updates_attribute_price_if_variant_present(self):
        prod_with_attrs = Product.objects.create(
            user=self.user,
            nombre="Vela Número",
            precio=Decimal("1000.00"),
            atributos_precio={"Color": {"Dorado": 1000.0, "Plateado": 900.0}},
            stock=15,
        )
        item_variant = OrderItem.objects.create(
            order=self.order,
            product=prod_with_attrs,
            product_name="Vela Número",
            cantidad=1,
            precio_unitario=Decimal("1000.00"),
            atributos={"Color": "Dorado"},
        )

        OrderItemFormSet = inlineformset_factory(
            Order,
            OrderItem,
            form=OrderItemAdminForm,
            fields=("product", "cantidad", "precio_unitario", "actualizar_precio_producto"),
            extra=0,
        )
        data = {
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(item_variant.id),
            "items-0-product": str(prod_with_attrs.id),
            "items-0-cantidad": "1",
            "items-0-precio_unitario": "1250.00",
            "items-0-actualizar_precio_producto": "on",
        }
        formset = OrderItemFormSet(data, instance=self.order, prefix="items")
        self.assertTrue(formset.is_valid(), formset.errors)

        request = self.rf.post(f"/admin/orders/order/{self.order.id}/change/", data)
        request.user = self.user
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(request, "session", {})
        messages = FallbackStorage(request)
        setattr(request, "_messages", messages)

        self.admin.save_formset(request, None, formset, change=True)

        prod_with_attrs.refresh_from_db()
        self.assertEqual(prod_with_attrs.precio, Decimal("1250.00"))
        self.assertEqual(prod_with_attrs.atributos_precio["Color"]["Dorado"], 1250.0)
        # La otra variante no debe modificarse
        self.assertEqual(prod_with_attrs.atributos_precio["Color"]["Plateado"], 900.0)

    def test_manual_order_item_is_saved_without_catalog_product(self):
        OrderItemFormSet = inlineformset_factory(
            Order,
            OrderItem,
            form=OrderItemAdminForm,
            fields=("product", "product_name", "cantidad", "precio_unitario", "actualizar_precio_producto"),
            extra=0,
        )
        data = {
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-product": "",
            "items-0-product_name": "Globo metalizado especial x10",
            "items-0-cantidad": "3",
            "items-0-precio_unitario": "425.50",
        }
        formset = OrderItemFormSet(data, instance=self.order, prefix="items")
        self.assertTrue(formset.is_valid(), formset.errors)

        manual_item = formset.save()[0]
        self.assertIsNone(manual_item.product)
        self.assertEqual(manual_item.product_name, "Globo metalizado especial x10")
        self.assertEqual(manual_item.subtotal, Decimal("1276.50"))

    def test_item_requires_catalog_product_or_manual_name(self):
        form = OrderItemAdminForm(data={
            "cantidad": "1",
            "precio_unitario": "100.00",
            "product_name": "",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("product_name", form.errors)


class OrderWorkflowAdminTests(TestCase):
    def setUp(self):
        self.site = AdminSite()
        self.order_admin = OrderAdmin(Order, self.site)
        self.review_order_admin = ReviewOrderAdmin(ReviewOrder, self.site)
        self.pending_delivery_admin = PendingDeliveryOrderAdmin(PendingDeliveryOrder, self.site)
        self.paid_order_admin = PaidOrderAdmin(PaidOrder, self.site)
        self.rf = RequestFactory()
        self.user = User.objects.create_superuser(
            username="superadmin",
            email="superadmin@test.com",
            password="password123",
        )
        self.order_pending = Order.objects.create(
            user=self.user,
            nombre="Cliente Pendiente",
            email="pendiente@test.com",
            direccion="Calle 1",
            ciudad="CABA",
            status="created",
            total=Decimal("100.00"),
        )
        self.order_approved = Order.objects.create(
            user=self.user,
            nombre="Cliente Aprobado",
            email="aprobado@test.com",
            direccion="Calle 2",
            ciudad="CABA",
            status="approved",
            total=Decimal("200.00"),
        )
        self.order_review = Order.objects.create(
            user=self.user,
            nombre="Cliente A Revisar",
            email="revisar@test.com",
            direccion="Calle 2B",
            ciudad="CABA",
            status="review",
            total=Decimal("250.00"),
        )
        self.order_pending_delivery = Order.objects.create(
            user=self.user,
            nombre="Cliente Pendiente de Entrega",
            email="entrega@test.com",
            direccion="Calle 4",
            ciudad="CABA",
            status="shipped",
            total=Decimal("400.00"),
        )
        self.order_paid = Order.objects.create(
            user=self.user,
            nombre="Cliente Pagado",
            email="pagado@test.com",
            direccion="Calle 3",
            ciudad="CABA",
            status="paid",
            total=Decimal("300.00"),
        )

    def _make_post_request(self, path):
        req = self.rf.post(path)
        req.user = self.user
        setattr(req, "session", {})
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(req, "_messages", FallbackStorage(req))
        return req

    def test_order_admin_queryset_only_processing(self):
        req = self.rf.get("/admin/orders/order/")
        req.user = self.user
        qs = self.order_admin.get_queryset(req)

        self.assertIn(self.order_pending, qs)
        self.assertIn(self.order_approved, qs)
        self.assertNotIn(self.order_review, qs)
        self.assertNotIn(self.order_pending_delivery, qs)
        self.assertNotIn(self.order_paid, qs)

    def test_review_order_admin_queryset_only_review(self):
        req = self.rf.get("/admin/orders/revieworder/")
        req.user = self.user
        qs = self.review_order_admin.get_queryset(req)

        self.assertIn(self.order_review, qs)
        self.assertNotIn(self.order_pending, qs)
        self.assertNotIn(self.order_approved, qs)
        self.assertNotIn(self.order_pending_delivery, qs)
        self.assertNotIn(self.order_paid, qs)

    def test_pending_delivery_admin_queryset_only_delivery(self):
        req = self.rf.get("/admin/orders/pendingdeliveryorder/")
        req.user = self.user
        qs = self.pending_delivery_admin.get_queryset(req)

        self.assertIn(self.order_pending_delivery, qs)
        self.assertNotIn(self.order_pending, qs)
        self.assertNotIn(self.order_review, qs)
        self.assertNotIn(self.order_paid, qs)

    def test_paid_order_admin_queryset_only_paid(self):
        req = self.rf.get("/admin/orders/paidorder/")
        req.user = self.user
        qs = self.paid_order_admin.get_queryset(req)

        self.assertIn(self.order_paid, qs)
        self.assertNotIn(self.order_pending, qs)
        self.assertNotIn(self.order_review, qs)
        self.assertNotIn(self.order_pending_delivery, qs)

    # --- MOVING FROM PROCESAR ---
    def test_move_from_procesar_to_revisar(self):
        req = self._make_post_request("/admin/orders/order/")
        self.order_admin.mover_a_revisar(req, Order.objects.filter(pk=self.order_pending.pk))
        self.order_pending.refresh_from_db()
        self.assertEqual(self.order_pending.status, "review")

    def test_move_from_procesar_to_entregar(self):
        req = self._make_post_request("/admin/orders/order/")
        self.order_admin.mover_a_entregar(req, Order.objects.filter(pk=self.order_pending.pk))
        self.order_pending.refresh_from_db()
        self.assertEqual(self.order_pending.status, "shipped")

    def test_move_from_procesar_to_pagados(self):
        req = self._make_post_request("/admin/orders/order/")
        self.order_admin.mover_a_pagados(req, Order.objects.filter(pk=self.order_pending.pk))
        self.order_pending.refresh_from_db()
        self.assertEqual(self.order_pending.status, "paid")

    # --- MOVING FROM REVISAR ---
    def test_move_from_revisar_to_procesar(self):
        req = self._make_post_request("/admin/orders/revieworder/")
        self.review_order_admin.mover_a_procesar(req, ReviewOrder.objects.filter(pk=self.order_review.pk))
        self.order_review.refresh_from_db()
        self.assertEqual(self.order_review.status, "created")

    def test_move_from_revisar_to_entregar(self):
        req = self._make_post_request("/admin/orders/revieworder/")
        self.review_order_admin.mover_a_entregar(req, ReviewOrder.objects.filter(pk=self.order_review.pk))
        self.order_review.refresh_from_db()
        self.assertEqual(self.order_review.status, "shipped")

    def test_move_from_revisar_to_pagados(self):
        req = self._make_post_request("/admin/orders/revieworder/")
        self.review_order_admin.mover_a_pagados(req, ReviewOrder.objects.filter(pk=self.order_review.pk))
        self.order_review.refresh_from_db()
        self.assertEqual(self.order_review.status, "paid")

    # --- MOVING FROM ENTREGAR ---
    def test_move_from_entregar_to_procesar(self):
        req = self._make_post_request("/admin/orders/pendingdeliveryorder/")
        self.pending_delivery_admin.mover_a_procesar(req, PendingDeliveryOrder.objects.filter(pk=self.order_pending_delivery.pk))
        self.order_pending_delivery.refresh_from_db()
        self.assertEqual(self.order_pending_delivery.status, "created")

    def test_move_from_entregar_to_revisar(self):
        req = self._make_post_request("/admin/orders/pendingdeliveryorder/")
        self.pending_delivery_admin.mover_a_revisar(req, PendingDeliveryOrder.objects.filter(pk=self.order_pending_delivery.pk))
        self.order_pending_delivery.refresh_from_db()
        self.assertEqual(self.order_pending_delivery.status, "review")

    def test_move_from_entregar_to_pagados(self):
        req = self._make_post_request("/admin/orders/pendingdeliveryorder/")
        self.pending_delivery_admin.mover_a_pagados(req, PendingDeliveryOrder.objects.filter(pk=self.order_pending_delivery.pk))
        self.order_pending_delivery.refresh_from_db()
        self.assertEqual(self.order_pending_delivery.status, "paid")

    # --- MOVING FROM PAGADOS ---
    def test_move_from_pagados_to_procesar(self):
        req = self._make_post_request("/admin/orders/paidorder/")
        self.paid_order_admin.mover_a_procesar(req, PaidOrder.objects.filter(pk=self.order_paid.pk))
        self.order_paid.refresh_from_db()
        self.assertEqual(self.order_paid.status, "created")

    def test_move_from_pagados_to_revisar(self):
        req = self._make_post_request("/admin/orders/paidorder/")
        self.paid_order_admin.mover_a_revisar(req, PaidOrder.objects.filter(pk=self.order_paid.pk))
        self.order_paid.refresh_from_db()
        self.assertEqual(self.order_paid.status, "review")

    def test_move_from_pagados_to_entregar(self):
        req = self._make_post_request("/admin/orders/paidorder/")
        self.paid_order_admin.mover_a_entregar(req, PaidOrder.objects.filter(pk=self.order_paid.pk))
        self.order_paid.refresh_from_db()
        self.assertEqual(self.order_paid.status, "shipped")

    # --- BACKWARD COMPATIBILITY ALIASES ---
    def test_compatibility_action_aliases(self):
        req = self._make_post_request("/admin/orders/order/")
        self.order_admin.marcar_pagado(req, Order.objects.filter(pk=self.order_pending.pk))
        self.order_pending.refresh_from_db()
        self.assertEqual(self.order_pending.status, "paid")

        self.paid_order_admin.marcar_pendiente_entrega(req, PaidOrder.objects.filter(pk=self.order_paid.pk))
        self.order_paid.refresh_from_db()
        self.assertEqual(self.order_paid.status, "shipped")

        self.pending_delivery_admin.devolver_a_pagados(req, PendingDeliveryOrder.objects.filter(pk=self.order_pending_delivery.pk))
        self.order_pending_delivery.refresh_from_db()
        self.assertEqual(self.order_pending_delivery.status, "paid")

    def test_changelist_view_has_accurate_counts(self):
        req = self.rf.get("/admin/orders/order/")
        req.user = self.user
        setattr(req, "session", {})
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(req, "_messages", FallbackStorage(req))

        resp = self.order_admin.changelist_view(req)
        self.assertEqual(resp.context_data["pending_orders_count"], 2)
        self.assertEqual(resp.context_data["review_orders_count"], 1)
        self.assertEqual(resp.context_data["pending_delivery_orders_count"], 1)
        self.assertEqual(resp.context_data["paid_orders_count"], 1)

    def test_admin_app_models_ordered_sequence(self):
        from django.contrib import admin
        req = self.rf.get("/admin/")
        req.user = self.user
        apps = admin.site.get_app_list(req)
        orders_app = next(a for a in apps if a["app_label"] == "orders")
        model_names = [m["object_name"] for m in orders_app["models"]]
        expected = ["Order", "ReviewOrder", "PendingDeliveryOrder", "PaidOrder"]
        self.assertEqual(model_names, expected)


class CartSyncAndOrderValidationApiTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient
        from products.models import Offer, StoreSettings

        self.client = APIClient()
        self.user = User.objects.create_user(
            username="buyer1",
            email="buyer1@test.com",
            password="password123",
            name="Comprador Uno",
            phone="1155551234",
            address="Av. Siempre Viva 742",
            city="CABA",
            zip_code="1000",
        )
        self.seller = User.objects.create_superuser(
            username="seller",
            email="seller@test.com",
            password="password123",
        )
        StoreSettings.objects.update_or_create(pk=1, defaults={"min_order_amount": Decimal("1000.00")})

        self.prod_updated = Product.objects.create(
            user=self.seller,
            nombre="Globo Perlado",
            precio=Decimal("1500.00"),
            sin_stock=False,
            activo=True,
        )
        self.prod_out_of_stock = Product.objects.create(
            user=self.seller,
            nombre="Vela Sin Stock",
            precio=Decimal("800.00"),
            sin_stock=True,
            activo=True,
        )
        self.prod_variant = Product.objects.create(
            user=self.seller,
            nombre="Vela Ondulada",
            precio=Decimal("975.00"),
            atributos={"Color": ["Plateado", "Dorado"]},
            atributos_sin_stock={"Color": ["Plateado"]},
            atributos_precio={"Color": {"Plateado": 975.0, "Dorado": 1200.0}},
            sin_stock=False,
            activo=True,
        )
        self.prod_inactive = Product.objects.create(
            user=self.seller,
            nombre="Producto Pausado",
            precio=Decimal("2000.00"),
            sin_stock=False,
            activo=False,
        )
        self.offer_model = Offer

    def _shipping_payload(self):
        return {
            "name": "Comprador Uno",
            "email": "buyer1@test.com",
            "phone": "1155551234",
            "address": "Av. Siempre Viva 742",
            "city": "CABA",
            "zip": "1000",
        }

    def test_cart_validate_updates_prices_and_removes_unavailable_items(self):
        resp = self.client.post(
            "/api/cart/validate",
            {
                "items": [
                    {
                        "id": str(self.prod_updated.id),
                        "productId": str(self.prod_updated.id),
                        "price": 900.00,  # precio viejo en el carrito
                        "qty": 2,
                    },
                    {
                        "id": f"{self.prod_variant.id}::Color:Dorado",
                        "productId": str(self.prod_variant.id),
                        "attributes": {"Color": "Dorado"},
                        "price": 1000.00,
                        "qty": 1,
                    },
                    {
                        "id": str(self.prod_out_of_stock.id),
                        "productId": str(self.prod_out_of_stock.id),
                        "price": 800.00,
                        "qty": 1,
                    },
                    {
                        "id": f"{self.prod_variant.id}::Color:Plateado",
                        "productId": str(self.prod_variant.id),
                        "attributes": {"Color": "Plateado"},
                        "price": 975.00,
                        "qty": 1,
                    },
                    {
                        "id": str(self.prod_inactive.id),
                        "productId": str(self.prod_inactive.id),
                        "price": 2000.00,
                        "qty": 1,
                    },
                    {
                        "id": "999999",
                        "productId": "999999",
                        "name": "Producto Borrado",
                        "price": 500.00,
                        "qty": 1,
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["priceUpdated"])
        self.assertTrue(data["hasChanges"])
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["items"][0]["price"], 1500.0)
        self.assertTrue(data["items"][0]["priceChanged"])
        self.assertEqual(data["items"][1]["price"], 1200.0)
        self.assertEqual(len(data["removed"]), 4)
        reasons = {r["id"]: r["reason"] for r in data["removed"]}
        self.assertEqual(reasons[str(self.prod_out_of_stock.id)], "out_of_stock")
        self.assertEqual(reasons[f"{self.prod_variant.id}::Color:Plateado"], "variant_out_of_stock")
        self.assertEqual(reasons[str(self.prod_inactive.id)], "inactive")
        self.assertEqual(reasons["999999"], "not_found")

    def test_order_create_uses_current_db_price_for_order_and_pdf(self):
        from cotidjango.api_pdf import build_invoice_pdf

        self.client.force_authenticate(user=self.user)
        resp = self.client.post(
            "/api/orders",
            {
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "name": "Globo Perlado",
                        "price": 500.00,  # precio viejo que intenta enviar el cliente
                        "qty": 2,
                    }
                ],
                "shipping": self._shipping_payload(),
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.json())
        order_data = resp.json()["order"]
        self.assertEqual(order_data["items"][0]["price"], 1500.0)
        self.assertEqual(order_data["totals"]["amount"], 3000.0)

        order = Order.objects.get(pk=order_data["id"])
        self.assertEqual(order.total, Decimal("3000.00"))
        self.assertEqual(order.items.first().precio_unitario, Decimal("1500.00"))
        pdf_bytes = build_invoice_pdf(order)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

    def test_order_create_rejects_out_of_stock_product_and_variant(self):
        self.client.force_authenticate(user=self.user)
        resp = self.client.post(
            "/api/orders",
            {
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "price": 1500.00,
                        "qty": 1,
                    },
                    {
                        "productId": str(self.prod_out_of_stock.id),
                        "price": 800.00,
                        "qty": 1,
                    },
                    {
                        "productId": str(self.prod_variant.id),
                        "attributes": {"Color": "plateado"},
                        "price": 975.00,
                        "qty": 1,
                    },
                ],
                "shipping": self._shipping_payload(),
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.json()
        self.assertIn("outOfStockItems", data)
        self.assertEqual(len(data["outOfStockItems"]), 2)
        self.assertEqual(Order.objects.filter(user=self.user).count(), 0)

    def test_cart_validate_and_order_use_product_price_over_stale_identical_variant_map(self):
        # Caso real observado en BD: producto actualizado a 7128 pero atributos_precio conservo valores identicos viejos
        prod = Product.objects.create(
            user=self.seller,
            nombre="Poncho",
            precio=Decimal("7128.00"),
            atributos={"Talle": ["4", "6"]},
            atributos_precio={"Talle": {"4": 4702.53, "6": 4702.53}},
            sin_stock=False,
            activo=True,
        )
        resp = self.client.post(
            "/api/cart/validate",
            {
                "items": [
                    {
                        "id": f"{prod.id}::Talle:4",
                        "productId": str(prod.id),
                        "attributes": {"Talle": "4"},
                        "price": 4702.53,
                        "qty": 1,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["items"][0]["price"], 7128.0)

    def test_order_pdf_contains_updated_price_and_total(self):
        import re
        import zlib

        self.client.force_authenticate(user=self.user)
        # Cliente intenta comprar con precio viejo $500; precio real en BD es $1500
        create_resp = self.client.post(
            "/api/orders",
            {
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "name": "Globo Perlado",
                        "price": 500.00,
                        "qty": 2,
                    }
                ],
                "shipping": self._shipping_payload(),
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, 201)
        order_id = create_resp.json()["order"]["id"]

        pdf_resp = self.client.get(f"/api/orders/{order_id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")

        # Extraer texto de los streams ReportLab (ASCII85Decode + FlateDecode)
        import base64
        raw_pdf = pdf_resp.content
        extracted_chunks = []
        for match in re.finditer(rb"stream\r?\n(.*?)\r?\n?endstream", raw_pdf, flags=re.DOTALL):
            chunk = match.group(1).strip()
            try:
                raw_a85 = b"<~" + chunk if chunk.endswith(b"~>") and not chunk.startswith(b"<~") else chunk
                chunk = base64.a85decode(raw_a85, adobe=raw_a85.startswith(b"<~"))
            except Exception:
                pass
            try:
                chunk = zlib.decompress(chunk)
            except Exception:
                pass
            extracted_chunks.append(chunk.decode("latin-1", errors="ignore"))
        pdf_text = "\n".join(extracted_chunks)

        # Formato argentino usado en api_pdf.py: $1.500,00 y $3.000,00
        self.assertIn("1.500,00", pdf_text)
        self.assertIn("3.000,00", pdf_text)
        self.assertNotIn("500,00", pdf_text.replace("1.500,00", ""))

    def test_offer_discount_and_expiration_reflected_in_cart_and_order(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        offer = self.offer_model.objects.create(
            nombre="Promo 20%",
            porcentaje=Decimal("20.00"),
            producto=self.prod_updated,
            slug=f"xlsx-offer-product-{self.prod_updated.id}",
            activo=True,
            empieza=now - timedelta(hours=1),
            termina=now + timedelta(hours=1),
        )

        resp_active = self.client.post(
            "/api/cart/validate",
            {
                "items": [
                    {
                        "id": str(self.prod_updated.id),
                        "productId": str(self.prod_updated.id),
                        "price": 1500.00,
                        "qty": 1,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(resp_active.status_code, 200)
        self.assertEqual(resp_active.json()["items"][0]["price"], 1200.0)
        self.assertTrue(resp_active.json()["priceUpdated"])

        # Expira la oferta: vuelve al precio regular $1500
        offer.termina = now - timedelta(minutes=1)
        offer.save(update_fields=["termina"])

        self.client.force_authenticate(user=self.user)
        order_resp = self.client.post(
            "/api/orders",
            {
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "price": 1200.00,
                        "qty": 1,
                    }
                ],
                "shipping": self._shipping_payload(),
            },
            format="json",
        )
        self.assertEqual(order_resp.status_code, 201)
        self.assertEqual(order_resp.json()["order"]["items"][0]["price"], 1500.0)
        self.assertEqual(order_resp.json()["order"]["totals"]["amount"], 1500.0)

    def test_order_create_validates_min_amount_against_updated_price(self):
        # Si el precio en carrito viejo era $1500 (superaba minimo $1000), pero bajo a $400, debe rechazar por minimo
        self.prod_updated.precio = Decimal("400.00")
        self.prod_updated.save(update_fields=["precio"])

        self.client.force_authenticate(user=self.user)
        resp = self.client.post(
            "/api/orders",
            {
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "price": 1500.00,
                        "qty": 1,
                    }
                ],
                "shipping": self._shipping_payload(),
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("mínimo", resp.json()["error"].lower())

    def test_cart_validate_accent_and_case_insensitive_variant_out_of_stock(self):
        prod = Product.objects.create(
            user=self.seller,
            nombre="Globo Diseño",
            precio=Decimal("1000.00"),
            atributos={"Diseño": ["Corazón", "Estrella"]},
            atributos_sin_stock={"Diseño": ["Corazón"]},
            sin_stock=False,
            activo=True,
        )
        resp = self.client.post(
            "/api/cart/validate",
            {
                "items": [
                    {
                        "id": f"{prod.id}::Diseño:Corazón",
                        "productId": str(prod.id),
                        "attributes": {"diseno": "corazon"},
                        "price": 1000.00,
                        "qty": 1,
                    },
                    {
                        "id": f"{prod.id}::Diseño:Estrella",
                        "productId": str(prod.id),
                        "attributes": {"Diseño": "Estrella"},
                        "price": 1000.00,
                        "qty": 1,
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["attributes"], {"Diseño": "Estrella"})
        self.assertEqual(len(data["removed"]), 1)
        self.assertEqual(data["removed"][0]["reason"], "variant_out_of_stock")

    def test_admin_order_patch_keeps_explicit_admin_price_override(self):
        order = Order.objects.create(
            user=self.user,
            nombre="Comprador Uno",
            email="buyer1@test.com",
            direccion="Calle 1",
            ciudad="CABA",
            total=Decimal("1500.00"),
        )
        OrderItem.objects.create(
            order=order,
            product=self.prod_updated,
            product_name=self.prod_updated.nombre,
            cantidad=1,
            precio_unitario=Decimal("1500.00"),
        )
        self.client.force_authenticate(user=self.seller)
        resp = self.client.patch(
            f"/api/admin/orders/{order.id}",
            {
                "status": "approved",
                "items": [
                    {
                        "productId": str(self.prod_updated.id),
                        "name": self.prod_updated.nombre,
                        "price": 999.00,
                        "qty": 2,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["items"][0]["price"], 999.0)
        self.assertEqual(resp.json()["totals"]["amount"], 1998.0)
