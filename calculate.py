"""투자 횟수와 예산, 매수 수량을 외부 API 호출 없이 계산한다."""

import calendar
from decimal import Decimal
from typing import NamedTuple

PERIOD_LABEL = {"daily": "매일", "weekly": "매주", "monthly": "매월"}


class Purchase(NamedTuple):
    shares: int
    cost: Decimal
    balance: Decimal
    shortage: Decimal


def investment_count(period: str, year: int, month: int) -> int:
    if type(year) is not int or year < 1:
        raise ValueError("연도는 1 이상의 정수여야 합니다.")
    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError("월은 1부터 12 사이의 정수여야 합니다.")

    if period == "monthly":
        return 1
    if period not in PERIOD_LABEL:
        raise ValueError("/period 명령어로 투자 주기를 설정해 주세요.")

    # 휴장일은 따로 빼지 않는다. 매주는 월요일, 매일은 월~금을 센다.
    last_weekday = calendar.MONDAY if period == "weekly" else calendar.FRIDAY
    return sum(
        weekday <= last_weekday
        for day, weekday in calendar.Calendar().itermonthdays2(year, month)
        if day
    )


def ratios_of(portfolio: list) -> list[Decimal]:
    return [Decimal(str(stock["ratio"])) for stock in portfolio]


def valid_total(total: Decimal) -> bool:
    return abs(total - 100) <= Decimal("0.000001")


def allocate(data: dict, count: int) -> list[Decimal]:
    budget = Decimal(str(data["budget"]))
    if not budget.is_finite() or budget <= 0:
        raise ValueError("/budget 명령어로 월 예산을 설정해 주세요.")
    portfolio = data["portfolio"]
    if not portfolio:
        raise ValueError("먼저 /add 명령어로 종목을 추가해 주세요.")

    ratios = ratios_of(portfolio)
    if any(not ratio.is_finite() or not 0 <= ratio <= 100 for ratio in ratios):
        raise ValueError("종목별 비율은 0부터 100 사이여야 합니다.")
    total = sum(ratios)
    if not valid_total(total):
        raise ValueError(f"비율 합계가 {total}%입니다. 100%로 맞춰 주세요.")

    # 입력 오차 허용 범위 안에서도 총배정액이 1회 예산을 넘지 않도록 한다.
    return [budget * ratio / (total * count) for ratio in ratios]


def purchase(amount: Decimal, price: Decimal) -> Purchase:
    # 소수점은 최종 매수 수량에서만 버린다.
    shares = int(amount // price)
    cost = price * shares
    return Purchase(shares, cost, amount - cost, max(price - amount, Decimal(0)))
