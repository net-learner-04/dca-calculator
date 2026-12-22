"""토스증권의 종목 정보와 현재가를 조회한다. 주문 API는 사용하지 않는다."""

import re
from decimal import Decimal, InvalidOperation
from threading import Lock
from time import monotonic
from typing import NamedTuple

import requests

import config

BASE_URL = "https://openapi.tossinvest.com"
MAX_SYMBOLS = 200
_token_lock = Lock()
_token = None
_expires_at = 0


class ApiError(RuntimeError):
    """응답 원문이나 인증 정보 대신 사용자에게 보여줄 오류만 담는다."""


class Quote(NamedTuple):
    price: Decimal
    currency: str


def get_access_token(rejected=None) -> str:
    global _token, _expires_at

    if not config.TOSS_CLIENT_ID or not config.TOSS_CLIENT_SECRET:
        raise ApiError("토스증권 API 인증 정보를 확인해 주세요.")

    with _token_lock:
        now = monotonic()
        if _token and _token != rejected and now < _expires_at:
            return _token

        try:
            response = requests.post(
                f"{BASE_URL}/oauth2/token",
                data={"grant_type": "client_credentials"},
                auth=(config.TOSS_CLIENT_ID, config.TOSS_CLIENT_SECRET),
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            token = data["access_token"]
            lifetime = int(data.get("expires_in", 0))
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise ApiError("토스증권 토큰을 발급받지 못했습니다.") from exc

        if not isinstance(token, str) or not token:
            raise ApiError("토스증권 토큰이 비어 있습니다.")

        # 만료 직전에는 새 토큰을 발급한다. 유효기간이 없으면 재사용하지 않는다.
        _token = token
        _expires_at = now + lifetime - min(30, lifetime / 10)
        return token


def _get(endpoint: str, **params):
    token = get_access_token()
    try:
        for attempt in range(2):
            response = requests.get(
                f"{BASE_URL}/api/v1/{endpoint}",
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                timeout=10,
            )
            if response.status_code != 401 or attempt:
                break
            token = get_access_token(rejected=token)

        response.raise_for_status()
        return response.json(parse_float=Decimal)["result"]
    except requests.HTTPError as exc:
        status = exc.response.status_code
        if status in (400, 404, 422):
            raise ValueError("종목 코드를 확인해 주세요.") from exc
        raise ApiError(f"토스증권 조회에 실패했습니다. (HTTP {status})") from exc
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        raise ApiError("토스증권 응답을 확인할 수 없습니다.") from exc


def stock_name(code: str) -> str:
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]*", code):
        raise ValueError("종목 코드 형식이 올바르지 않습니다.")

    rows = _get("stocks", symbols=code)
    if not isinstance(rows, list):
        raise ApiError("종목 정보 응답이 올바르지 않습니다.")

    for row in rows:
        if isinstance(row, dict) and row.get("symbol") == code:
            name = row.get("name") or row.get("englishName")
            if isinstance(name, str) and name.strip():
                return name.strip()
            raise ApiError(f"{code}의 종목명을 확인할 수 없습니다.")
    raise ValueError(f"{code}에 해당하는 종목이 없습니다.")


def _positive(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def get_prices(codes: list[str]) -> dict[str, Quote]:
    if not codes:
        raise ValueError("먼저 /add 명령어로 종목을 추가해 주세요.")

    batches = [codes[i:i + MAX_SYMBOLS] for i in range(0, len(codes), MAX_SYMBOLS)]
    batches.reverse()
    quotes = {}
    error = None
    while batches:
        batch = batches.pop()
        try:
            rows = _get("prices", symbols=",".join(batch))
            if not isinstance(rows, list):
                raise ApiError("시세 응답이 올바르지 않습니다.")
        except ValueError:
            # 잘못된 코드 하나로 묶음 요청이 거절되면 그 종목만 분리한다.
            if len(batch) > 1:
                mid = len(batch) // 2
                batches.extend([batch[mid:], batch[:mid]])
            continue
        except ApiError as exc:
            error = exc
            continue

        for row in rows:
            if not isinstance(row, dict) or row.get("symbol") not in batch:
                continue
            price = _positive(row.get("lastPrice"))
            currency = row.get("currency")
            if price is not None and currency in ("KRW", "USD"):
                quotes[row["symbol"]] = Quote(price, currency)

    if not quotes and error is not None:
        raise error
    return quotes


def usd_rate() -> Decimal:
    result = _get("exchange-rate", baseCurrency="USD", quoteCurrency="KRW")
    if (
        isinstance(result, dict)
        and result.get("baseCurrency") == "USD"
        and result.get("quoteCurrency") == "KRW"
    ):
        rate = _positive(result.get("rate"))
        if rate is not None:
            return rate
    raise ApiError("원화 환산에 필요한 환율을 확인할 수 없습니다.")
