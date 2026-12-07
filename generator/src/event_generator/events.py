"""Synthetic device-rental subscription events (contract: docs/events.md).

Each *story* is a short, internally consistent slice of one order's lifecycle:
  - new order:  order_placed -> payment_processed(initial; one retry on failure) -> order_shipped
  - monthly:    payment_processed(monthly; one retry on failure), order placed before the window
  - return:      return_completed for an existing order
  - buyout:      buyout_completed for an existing order
"""

from __future__ import annotations

import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

SCHEMA_VERSION = 1

RENTAL_MONTHS = (1, 3, 6, 12, 18, 24)
COUNTRIES = ("DE", "DE", "DE", "AT", "NL", "ES", "US")
CARRIERS = ("DHL", "DPD", "UPS", "Hermes", "PostNL")
WAREHOUSES = ("BER-1", "BER-2", "AMS-1", "MAD-1")
PAYMENT_METHODS = ("card", "card", "paypal", "sepa")
FAILURE_REASONS = ("insufficient_funds", "card_expired", "do_not_honor", "authentication_failed")
CONDITIONS = ("like_new", "like_new", "good", "good", "damaged")


@dataclass(frozen=True, slots=True)
class Product:
    sku: str
    category: str
    monthly_price: Decimal


CATALOG: tuple[Product, ...] = (
    Product("SKU-PHN-A15-128", "smartphone", Decimal("39.90")),
    Product("SKU-PHN-P9-256", "smartphone", Decimal("44.90")),
    Product("SKU-LAP-AIR13-M4", "laptop", Decimal("69.90")),
    Product("SKU-LAP-XPS14", "laptop", Decimal("74.90")),
    Product("SKU-TAB-PRO11", "tablet", Decimal("34.90")),
    Product("SKU-CON-PS5-SLIM", "console", Decimal("29.90")),
    Product("SKU-CON-SWITCH2", "console", Decimal("24.90")),
    Product("SKU-WEA-WATCH10", "wearable", Decimal("14.90")),
    Product("SKU-CAM-R7", "camera", Decimal("59.90")),
    Product("SKU-VRH-QUEST3", "vr_headset", Decimal("27.90")),
)

STORY_WEIGHTS = {"new_order": 45, "monthly_payment": 40, "return": 10, "buyout": 5}


def _iso(ts: datetime) -> str:
    return ts.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    event_type: str
    event_ts: datetime
    order_id: str
    customer_id: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(
            {
                "event_id": self.event_id,
                "event_type": self.event_type,
                "event_ts": _iso(self.event_ts),
                "schema_version": SCHEMA_VERSION,
                "order_id": self.order_id,
                "customer_id": self.customer_id,
                "data": self.data,
            },
            separators=(",", ":"),
        )


@dataclass(slots=True)
class _Order:
    order_id: str
    customer_id: str
    device_id: str
    product: Product
    rental_months: int
    country: str


class StoryFactory:
    """Produces lifecycle stories from a seeded RNG (same seed -> same stories)."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng

    # ---------- ids ----------
    def _hex(self, n: int) -> str:
        return f"{self.rng.getrandbits(4 * n):0{n}x}"

    def _uuid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def _new_order(self) -> _Order:
        return _Order(
            order_id=f"ord_{self._hex(12)}",
            customer_id=f"cus_{self._hex(10)}",
            device_id=f"dev_{self._hex(10)}",
            product=self.rng.choice(CATALOG),
            rental_months=self.rng.choice(RENTAL_MONTHS),
            country=self.rng.choice(COUNTRIES),
        )

    def _event(self, order: _Order, event_type: str, ts: datetime, data: dict[str, Any]) -> Event:
        return Event(self._uuid(), event_type, ts, order.order_id, order.customer_id, data)

    def _payment(self, order: _Order, ts: datetime, payment_type: str, succeeded: bool) -> Event:
        data: dict[str, Any] = {
            "payment_id": f"pay_{self._hex(12)}",
            "payment_type": payment_type,
            "status": "succeeded" if succeeded else "failed",
            "amount": str(order.product.monthly_price),
            "currency": "USD" if order.country == "US" else "EUR",
            "method": self.rng.choice(PAYMENT_METHODS),
        }
        if not succeeded:
            data["failure_reason"] = self.rng.choice(FAILURE_REASONS)
        return self._event(order, "payment_processed", ts, data)

    def _payment_with_retry(
        self, order: _Order, ts: datetime, payment_type: str
    ) -> tuple[list[Event], datetime | None]:
        """One attempt, retried once on failure. Returns events and success time (None = failed)."""
        if self.rng.random() < 0.92:
            return [self._payment(order, ts, payment_type, succeeded=True)], ts
        events = [self._payment(order, ts, payment_type, succeeded=False)]
        retry_ts = ts + timedelta(hours=self.rng.uniform(1, 30))
        ok = self.rng.random() < 0.75
        events.append(self._payment(order, retry_ts, payment_type, succeeded=ok))
        return events, retry_ts if ok else None

    # ---------- stories ----------
    def new_order(self, start: datetime) -> list[Event]:
        order = self._new_order()
        events = [
            self._event(
                order,
                "order_placed",
                start,
                {
                    "device_id": order.device_id,
                    "product_sku": order.product.sku,
                    "category": order.product.category,
                    "rental_months": order.rental_months,
                    "monthly_price": str(order.product.monthly_price),
                    "country": order.country,
                },
            )
        ]
        pay_ts = start + timedelta(seconds=self.rng.uniform(5, 900))
        payments, paid_at = self._payment_with_retry(order, pay_ts, "initial")
        events += payments
        if paid_at is not None:
            ship_ts = paid_at + timedelta(hours=self.rng.uniform(2, 36))
            events.append(
                self._event(
                    order,
                    "order_shipped",
                    ship_ts,
                    {
                        "shipment_id": f"shp_{self._hex(10)}",
                        "carrier": self.rng.choice(CARRIERS),
                        "warehouse": self.rng.choice(WAREHOUSES),
                        "tracking_number": self._hex(16).upper(),
                    },
                )
            )
        return events

    def monthly_payment(self, start: datetime) -> list[Event]:
        events, _ = self._payment_with_retry(self._new_order(), start, "monthly")
        return events

    def return_completed(self, start: datetime) -> list[Event]:
        order = self._new_order()
        months = self.rng.randint(max(1, order.rental_months - 2), order.rental_months + 3)
        return [
            self._event(
                order,
                "return_completed",
                start,
                {
                    "device_id": order.device_id,
                    "condition": self.rng.choice(CONDITIONS),
                    "months_rented": months,
                },
            )
        ]

    def buyout_completed(self, start: datetime) -> list[Event]:
        order = self._new_order()
        months = self.rng.randint(1, order.rental_months)
        remaining = max(1, order.rental_months - months)
        price = (order.product.monthly_price * remaining * Decimal("0.6")).quantize(Decimal("0.01"))
        return [
            self._event(
                order,
                "buyout_completed",
                start,
                {
                    "device_id": order.device_id,
                    "buyout_price": str(price),
                    "currency": "USD" if order.country == "US" else "EUR",
                    "months_rented": months,
                },
            )
        ]

    def story(self, start: datetime) -> list[Event]:
        kind = self.rng.choices(list(STORY_WEIGHTS), weights=list(STORY_WEIGHTS.values()))[0]
        builders = {
            "new_order": self.new_order,
            "monthly_payment": self.monthly_payment,
            "return": self.return_completed,
            "buyout": self.buyout_completed,
        }
        return builders[kind](start)
