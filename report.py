"""텔레그램에 보낼 한국어 설정, 시세, 투자 계산 결과를 만든다."""

from decimal import ROUND_CEILING, Decimal

from calculate import PERIOD_LABEL, purchase, ratios_of, valid_total
from toss import Quote


def won(value) -> str:
    return f"{int(value):,}원"


def label(stock: dict) -> str:
    return f"{stock['name']} ({stock['code']})"


def quote_text(quote: Quote) -> str:
    value = format(quote.price, ",f")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return f"{value}원" if quote.currency == "KRW" else f"{value} USD"


def settings(data: dict) -> str:
    stocks = data["portfolio"]
    lines = [
        "현재 설정",
        f"월 예산 {won(data['budget'])}",
        f"투자 주기 {PERIOD_LABEL.get(data['period'], '미설정')}",
        "",
    ]
    if not stocks:
        lines.append("등록된 종목이 없습니다. /add 명령어로 추가해 주세요.")
    else:
        lines.extend(f"{label(stock)} · {stock['ratio']}%" for stock in stocks)
        total = sum(ratios_of(stocks))
        lines.append(f"\n비율 합계 {total}%")
        if not valid_total(total):
            lines.append("계산하려면 비율 합계를 100%로 맞춰 주세요.")
    return "\n".join(lines)


def prices(stocks: list, quotes: dict) -> str:
    lines = ["현재가"]
    for stock in stocks:
        quote = quotes.get(stock["code"])
        value = quote_text(quote) if quote else "시세 조회 실패"
        lines.append(f"{label(stock)} · {value}")
    return "\n".join(lines)


def investment(data, now, count, amounts, quotes, rate=None, preview=False) -> str:
    budget = Decimal(str(data["budget"]))
    per_run = budget / count
    period = PERIOD_LABEL[data["period"]]
    title = "예산 미리보기" if preview else "투자 계산"
    lines = [
        f"{now.year}년 {now.month}월 {title}",
        f"월 예산 {won(budget)} · {period} {count}회",
        f"1회 예산 {won(per_run)}",
    ]
    if rate is not None:
        lines.append(f"적용 환율 1 USD = {rate:,f}원")

    spent = Decimal(0)
    priced_budget = Decimal(0)
    missing = 0
    for stock, amount in zip(data["portfolio"], amounts):
        lines.extend(["", f"{label(stock)} · {stock['ratio']}%"])
        quote = quotes.get(stock["code"])
        if quote is None or (quote.currency == "USD" and rate is None):
            missing += 1
            reason = "시세 조회 실패" if quote is None else "환율 조회 실패"
            lines.append(f"배정 {won(amount)} · {reason}")
            continue

        price = quote.price if quote.currency == "KRW" else quote.price * rate
        result = purchase(amount, price)
        lines.append(f"현재가 {quote_text(quote)} · 배정 {won(amount)}")
        lines.append(f"매수 가능 {result.shares:,}주 · 예상 매수액 {won(result.cost)}")
        lines.append(f"잔액 {won(result.balance)}")
        if result.shortage:
            # 원 단위로 얼마를 더 넣어야 1주가 되는지 표시한다.
            needed = result.shortage.to_integral_value(rounding=ROUND_CEILING)
            lines.append(f"1주 매수에 {won(needed)} 부족")
        spent += result.cost
        priced_budget += amount

    lines.append("")
    if missing:
        lines.append(f"계산 제외 {missing}종목 · 미확인 배정액 {won(per_run - priced_budget)}")
        if not priced_budget:
            return "\n".join(lines)
        lines.append(f"조회된 종목 기준 · 배정 {won(priced_budget)}")
    else:
        # 반복 소수로 나뉜 배정액을 합할 때 생길 수 있는 원 미만 오차를 피한다.
        priced_budget = per_run
    lines.extend([
        f"총 매수 예상액 {won(spent)}",
        f"총 잔액 {won(priced_budget - spent)}",
        f"예산 사용률 {spent / priced_budget:.1%}",
    ])
    return "\n".join(lines)
