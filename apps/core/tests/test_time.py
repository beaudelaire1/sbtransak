from datetime import UTC, date, datetime

import pytest
import time_machine

from apps.core.time import business_date


def test_after_21h_in_cayenne_utc_is_already_tomorrow():
    at = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)  # 20 h 30 à Cayenne
    assert business_date(at) == date(2026, 12, 31)
    at = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)  # 21 h 30 à Cayenne, le 31
    assert business_date(at) == date(2026, 12, 31)


@time_machine.travel(datetime(2027, 3, 1, 2, 0, tzinfo=UTC))
def test_default_is_now_in_cayenne():
    assert business_date() == date(2027, 2, 28)


def test_naive_datetime_is_refused():
    with pytest.raises(ValueError):
        business_date(datetime(2027, 1, 1, 12, 0))  # noqa: DTZ001
