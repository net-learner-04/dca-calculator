import calendar
import math
from decimal import Decimal, InvalidOperation

import requests

import config


def get_weekly_count(year: int, month: int) -> int:
    weeks = calendar.monthcalendar(year, month)
    # 월요일을 기준으로 해당 월의 주간 투자 횟수 계산
    target_weekday = calendar.MONDAY

    return sum(
        1 for week in weeks
        if week[target_weekday] != 0
    )


def get_daily_count(year: int, month: int) -> int:
    _, total = calendar.monthrange(year, month)

    # 예산 배분 기준이므로 휴장일과 관계없이 월~금을 모두 센다.
    return sum(
        1 for day in range(1, total + 1)
        if calendar.weekday(year, month, day) < 5
    )


def monthly_allocation_amount(data: dict) -> list[Decimal]:
    budget = data["budget"]
    portfolio = data["portfolio"]

    if type(budget) not in (int, float) or not math.isfinite(budget) or budget <= 0:
        raise ValueError("투자 예산은 0보다 큰 숫자여야 합니다.")

    if not isinstance(portfolio, list) or len(portfolio) == 0:
        raise ValueError("포트폴리오에 종목을 하나 이상 등록해야 합니다.")

    # 실수 연산 오차로 한 주 가격에 딱 맞는 예산이 부족해지지 않도록 한다.
    budget = Decimal(str(budget))
    ratio_total = Decimal(0)
    results = []

    for stock in portfolio:
        ratio = stock["ratio"]
        if type(ratio) not in (int, float) or not math.isfinite(ratio) or ratio < 0:
            raise ValueError("종목 비율은 0 이상의 숫자여야 합니다.")

        ratio = Decimal(str(ratio))
        ratio_total += ratio
        results.append(budget * ratio / 100)

    if abs(ratio_total - 100) > Decimal("0.000001"):
        raise ValueError("종목별 비율의 합계는 100이어야 합니다.")

    return results


def investment_amount(data: dict, year: int, month: int) -> list[Decimal]:
    if not isinstance(year, int) or isinstance(year, bool) or year < 1:
        raise ValueError("연도는 1 이상의 정수여야 합니다.")

    if not isinstance(month, int) or isinstance(month, bool) or not 1 <= month <= 12:
        raise ValueError("월은 1부터 12 사이의 정수여야 합니다.")

    count = data["period"]
    amount = monthly_allocation_amount(data)

    number_of_investments = 0

    if count == "daily":
        number_of_investments = get_daily_count(year, month)
    elif count == "weekly":
        number_of_investments = get_weekly_count(year, month)
    elif count == "monthly":
        number_of_investments = 1
    else:
        raise ValueError("투자 주기는 daily, weekly, monthly 중 하나여야 합니다.")

    if number_of_investments <= 0:
        raise ValueError("투자 횟수가 0 이하입니다.")

    return [allocation / number_of_investments for allocation in amount]


def get_current_price(token: str, codes: list) -> dict:
    if not token:
        raise ValueError("API 액세스 토큰이 없습니다.")

    if not isinstance(codes, list) or len(codes) == 0:
        raise ValueError("종목 코드가 올바르지 않습니다.")

    url = f"{config.BASE_URL}/api/v1/prices"
    params = {"symbols": ",".join(codes)}
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.get(url, headers=headers, params=params, timeout=10)

        if response.status_code != 200:
            raise RuntimeError(f"시세 조회 요청 실패: {response.status_code} {response.text}")

        data = response.json(parse_float=Decimal)

    except requests.RequestException as e:
        raise RuntimeError(f"시세 조회 요청 실패: {e}") from e
    except ValueError as e:
        raise RuntimeError("API 응답이 올바른 JSON 형식이 아닙니다.") from e

    return data


def available_purchase(portfolio: list, amounts: list[Decimal]) -> list[int]:
    # 이미 계산한 1회 투자금을 사용한다.
    if len(portfolio) != len(amounts):
        raise ValueError("종목 수와 투자 금액 수가 일치하지 않습니다.")

    token = config.get_access_token()
    codes = [stock["code"] for stock in portfolio]
    price_data = get_current_price(token, codes)

    # 시세 응답의 순서가 포트폴리오와 달라도 종목 코드로 연결한다.
    prices = {item["symbol"]: item["lastPrice"] for item in price_data["result"]}
    results = []

    for code, amount in zip(codes, amounts):
        if code not in prices:
            raise ValueError(f"{code}의 시세를 조회할 수 없습니다.")

        try:
            price = Decimal(str(prices[code]))
        except InvalidOperation as e:
            raise ValueError(f"{code}의 주가 데이터가 올바르지 않습니다.") from e

        if not price.is_finite() or price <= 0:
            raise ValueError(f"{code}의 주가 데이터가 올바르지 않습니다.")

        # 현재가의 소수점은 유지하고 매수 수량만 정수로 내린다.
        results.append(int(amount // price))

    return results
