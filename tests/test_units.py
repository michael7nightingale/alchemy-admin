"""Field parsing and formatting, filters and small helpers."""

import enum
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import ARRAY, JSON, Column, DateTime, Enum, Float, Integer, Interval, LargeBinary, Numeric, String, Uuid

from alchemy_admin import Widget, email, max_value, min_length, min_value, register_type
from alchemy_admin import fields as f
from alchemy_admin.theme import colors_css, page_range


class Color(enum.Enum):
    RED = "red"


def field(column_type, **options):
    return f.column_field("x", Column("x", column_type, **options))


@pytest.mark.parametrize(
    "column_type, raw, value",
    [
        (String, "a\r\nb", "a\nb"),
        (Integer, " 5 ", 5),
        (Float, "1.5", 1.5),
        (Numeric(10, 2), "1.10", Decimal("1.10")),
        (f.sat.Date, "2026-01-31", date(2026, 1, 31)),
        (f.sat.Time, "10:20:30", time(10, 20, 30)),
        (DateTime, "2026-01-31T10:20:30", datetime(2026, 1, 31, 10, 20, 30)),
        (Interval, "2 01:00:05", timedelta(days=2, hours=1, seconds=5)),
        (JSON, '{"a": [1]}', {"a": [1]}),
        (Uuid, "12345678-1234-5678-1234-567812345678", uuid.UUID("12345678-1234-5678-1234-567812345678")),
        (Enum(Color), "RED", Color.RED),
        (ARRAY(Integer), "1\n2\n", [1, 2]),
    ],
)
def test_round_trip(column_type, raw, value):
    spec = field(column_type)
    assert f.parse(spec, raw) == value
    assert f.parse(spec, f.to_input(spec, value)) == value


def test_empty_invalid_and_special():
    assert f.parse(field(Integer), "") is None and f.to_input(field(Integer), None) == ""
    assert f.parse(field(f.sat.Boolean, nullable=False), "on") is True
    assert f.parse(field(f.sat.Boolean), "") is None
    for column_type, raw in (
        (Integer, "x"),
        (Numeric, "x"),
        (Enum(Color), "BLUE"),
        (JSON, "{"),
        (Interval, "1:2:3:4"),
        (f.sat.Date, "31.01.2026"),
    ):
        with pytest.raises(ValueError):
            f.parse(field(column_type), raw)
    assert field(LargeBinary).readonly and field(ARRAY(JSON)).readonly
    aware = field(DateTime(timezone=True))
    moscow = datetime(2026, 1, 1, 3, tzinfo=timezone(timedelta(hours=3)))
    assert f.to_input(aware, moscow) == "2026-01-01T00:00:00"
    assert f.parse(aware, "2026-01-01T00:00:00") == moscow


def test_registered_type():
    class Money(f.sat.TypeDecorator):
        impl = String
        cache_ok = True

    class MoneyWidget(Widget):
        def parse(self, raw):
            return raw.strip("$")

    register_type(Money, MoneyWidget())
    try:
        spec = field(Money)
        assert spec.kind == "custom" and f.parse(spec, "$5") == "5" and f.to_input(spec, 5) == "5"
    finally:
        f._TYPE_WIDGETS.pop(Money)


def test_validators():
    for check, good, bad in (
        (min_value(1), 1, 0),
        (max_value(1), 1, 2),
        (min_length(2), "ab", "a"),
        (email, "a@b.co", "a@b"),
    ):
        check(good)
        with pytest.raises(ValueError):
            check(bad)


def test_pages_and_colors():
    assert page_range(1, 1) == [1]
    assert page_range(10, 20) == [1, None, 8, 9, 10, 11, 12, None, 20]
    assert "--color-primary-600:color-mix(in oklab, #123456 100%" in colors_css("#123456")
    assert "oklch(55.8%" in colors_css(None)
