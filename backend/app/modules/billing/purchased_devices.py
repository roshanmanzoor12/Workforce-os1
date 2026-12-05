"""Server-approved fixed-price bundles. No client-supplied seat grants."""
import json
import re
from dataclasses import dataclass

MAX_DEVICES = 1_000_000
PAID_PLANS = {"starter", "professional", "business"}

@dataclass(frozen=True)
class PriceBundle:
    plan: str
    devices: int | None


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate billing price configuration.")
        result[key] = value
    return result


def price_bundles(standard_prices, custom_json):
    """Standard price IDs retain configured defaults. Custom IDs are fixed bundles."""
    result = {}
    for plan, price in standard_prices:
        if not price:
            continue
        if plan not in PAID_PLANS or price in result:
            raise ValueError("Ambiguous standard billing price configuration.")
        result[price] = PriceBundle(plan, None)
    custom = json.loads(custom_json, object_pairs_hook=_unique_pairs)
    if not isinstance(custom, dict):
        raise ValueError("Custom billing prices must be an object.")
    for price, item in custom.items():
        if not re.fullmatch(r"price_[A-Za-z0-9_]{1,180}", price) or price in result:
            raise ValueError("Invalid or duplicate custom billing price.")
        if not isinstance(item, dict) or set(item) != {"plan", "devices"}:
            raise ValueError("Custom price requires plan and devices.")
        plan, devices = item["plan"], item["devices"]
        if not isinstance(plan, str) or plan not in PAID_PLANS or type(devices) is not int or not 1 <= devices <= MAX_DEVICES:
            raise ValueError("Invalid custom billing bundle.")
        result[price] = PriceBundle(plan, devices)
    return result


def verified_bundle(item, bundles):
    """Only one fixed recurring licensed unit is supported; never multiply guesses."""
    if not isinstance(item, dict) or type(item.get("quantity")) is not int or item["quantity"] != 1:
        raise ValueError("Unsupported subscription quantity.")
    price = item.get("price")
    if not isinstance(price, dict) or not isinstance(price.get("id"), str) or price["id"] not in bundles:
        raise ValueError("Subscription price is not mapped to a plan.")
    bundle = bundles[price["id"]]
    if bundle.devices is not None:
        recurring = price.get("recurring") or {}
        if (price.get("billing_scheme") != "per_unit" or recurring.get("usage_type") != "licensed"
                or recurring.get("interval") not in {"month", "year"} or recurring.get("interval_count") != 1
                or price.get("transform_quantity") is not None or type(price.get("unit_amount")) is not int
                or price["unit_amount"] <= 0):
            raise ValueError("Custom price must be a fixed paid recurring bundle.")
    return bundle


def resolved_device_limit(subscription, default_limit):
    """A verified custom grant cannot be inherited by a local trial/free account."""
    if subscription is None:
        return default_limit
    purchased = subscription.purchased_device_limit
    if purchased is None:
        return default_limit
    if (type(purchased) is not int or not 1 <= purchased <= MAX_DEVICES
            or subscription.provider != "stripe" or not subscription.provider_subscription_id
            or subscription.plan_code not in PAID_PLANS):
        raise ValueError("Invalid stored purchased device allowance.")
    return purchased
