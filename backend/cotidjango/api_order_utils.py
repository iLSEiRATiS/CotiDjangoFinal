from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata


def normalize_match_text(value):
    text = str(value or "").strip().lower()
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def extract_base_product_id(raw_id):
    if raw_id is None:
        return None
    raw_str = str(raw_id).strip()
    if not raw_str:
        return None
    base = raw_str.split("::", 1)[0].strip()
    merged_match = re.match(r"^merged-(?:[^-]+)-(.+)$", base, flags=re.IGNORECASE)
    if merged_match:
        return merged_match.group(1).strip()
    return base


def _to_decimal(value, default=Decimal("0.00")):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return default


def order_item_name(item):
    if getattr(item, "product_name", ""):
        return item.product_name
    if getattr(item, "product", None):
        return item.product.nombre
    return "Producto"


def order_item_attrs_label(attrs, prefix=" (", separator="; ", suffix=")"):
    if not isinstance(attrs, dict) or not attrs:
        return ""
    parts = []
    for key, value in attrs.items():
        if isinstance(value, list):
            value = ", ".join(str(x) for x in value)
        if value not in (None, ""):
            parts.append(f"{key}: {value}")
    if not parts:
        return ""
    return f"{prefix}{separator.join(parts)}{suffix}"


def normalize_order_item_attrs(raw_attrs):
    return raw_attrs if isinstance(raw_attrs, dict) else {}


def build_order_item_display_name(base_name, attrs):
    return f"{base_name}{order_item_attrs_label(attrs)}" if base_name else ""


def is_product_item_available(product, attrs=None):
    """Verify whether a catalog product (and selected variant attributes) is active and in stock."""
    if product is None:
        return False, "not_found", "Producto no encontrado"
    if not getattr(product, "activo", True):
        return False, "inactive", "Producto no disponible"
    if bool(getattr(product, "sin_stock", False)):
        return False, "out_of_stock", "Producto sin stock"

    attrs_sin_stock = getattr(product, "atributos_sin_stock", None) or {}
    if isinstance(attrs_sin_stock, dict) and isinstance(attrs, dict) and attrs:
        normalized_disabled = {}
        for attr_key, disabled_values in attrs_sin_stock.items():
            if not isinstance(disabled_values, list):
                continue
            normalized_disabled[normalize_match_text(attr_key)] = {
                normalize_match_text(val) for val in disabled_values if str(val or "").strip() != ""
            }

        for attr_key, selected_val in attrs.items():
            disabled_set = normalized_disabled.get(normalize_match_text(attr_key))
            if not disabled_set:
                continue
            selected_list = selected_val if isinstance(selected_val, list) else [selected_val]
            for val in selected_list:
                if normalize_match_text(val) in disabled_set:
                    return False, "variant_out_of_stock", "Variante sin stock"

    return True, "ok", ""


def resolve_current_product_price(product, attrs=None, resolve_discount_fn=None):
    """Compute the authoritative current unit price for a product/variant, including active offers."""
    if product is None:
        return Decimal("0.00")

    product_price = _to_decimal(getattr(product, "precio", 0), Decimal("0.00"))
    base_price = product_price

    attrs_price = getattr(product, "atributos_precio", None) or {}
    if isinstance(attrs_price, dict) and isinstance(attrs, dict) and attrs:
        norm_price_maps = {
            normalize_match_text(attr_key): attr_map
            for attr_key, attr_map in attrs_price.items()
            if isinstance(attr_map, dict)
        }
        for attr_key, selected_val in attrs.items():
            if isinstance(selected_val, list):
                continue
            attr_map = norm_price_maps.get(normalize_match_text(attr_key))
            if not attr_map:
                continue
            positive_prices = [
                _to_decimal(v, Decimal("0.00"))
                for v in attr_map.values()
            ]
            positive_prices = [p for p in positive_prices if p > 0]
            has_distinct_variant_prices = len(set(positive_prices)) > 1
            if not has_distinct_variant_prices and product_price > 0:
                continue

            selected_norm = normalize_match_text(selected_val)
            for opt_key, opt_price in attr_map.items():
                if normalize_match_text(opt_key) == selected_norm:
                    candidate = _to_decimal(opt_price, Decimal("0.00"))
                    if candidate > 0:
                        base_price = candidate
                    break

    final_price = base_price
    if resolve_discount_fn is not None:
        discount = resolve_discount_fn(product)
        if discount:
            if discount.get("has_exact_offer_price"):
                final_price = _to_decimal(discount.get("final_price"), base_price)
            else:
                pct = _to_decimal((discount.get("meta") or {}).get("percent"), Decimal("0.00"))
                if pct > 0:
                    final_price = base_price * (Decimal("1.00") - (pct / Decimal("100")))

    if final_price < 0:
        final_price = Decimal("0.00")
    return final_price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def build_order_item_input(raw, resolve_product, resolve_discount_fn=None, force_current_price=False):
    raw_id = raw.get("productId") or raw.get("product_id") or raw.get("product") or raw.get("id") or raw.get("slug")
    product_id = extract_base_product_id(raw_id)
    product = resolve_product(product_id)
    try:
        qty = max(1, int(raw.get("qty") or raw.get("cantidad") or 1))
    except (TypeError, ValueError):
        qty = 1

    attrs = normalize_order_item_attrs(raw.get("attributes") or raw.get("atributos") or {})
    available, unavailable_reason, unavailable_label = is_product_item_available(product, attrs)

    if force_current_price:
        price = resolve_current_product_price(product, attrs, resolve_discount_fn) if product else Decimal("0.00")
        base_name = (product.nombre if product else None) or raw.get("name") or ""
    else:
        raw_price = raw.get("price")
        if raw_price is None and product:
            price = resolve_current_product_price(product, attrs, resolve_discount_fn)
        else:
            price = _to_decimal(raw_price, Decimal("0.00"))
        base_name = raw.get("name") or (product.nombre if product else "")

    name = build_order_item_display_name(base_name, attrs)
    return {
        "product": product,
        "raw_product_id": product_id,
        "qty": qty,
        "price": price,
        "name": name,
        "base_name": base_name,
        "attrs": attrs,
        "available": available,
        "unavailable_reason": unavailable_reason,
        "unavailable_label": unavailable_label,
    }
