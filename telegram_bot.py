import asyncio
import logging
import os
import re
from datetime import datetime
from decimal import Decimal
from functools import wraps
from time import monotonic
from zoneinfo import ZoneInfo

from telegram import BotCommand, BotCommandScopeChat, Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

import config
import report
import toss
from calculate import PERIOD_LABEL, allocate, investment_count

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # 요청 주소에 포함된 봇 토큰 보호
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OWNER_ID = int(os.environ["TELEGRAM_OWNER_ID"])
KST = ZoneInfo("Asia/Seoul")


async def reply(message, text: str) -> None:
    # 종목 수가 많은 경우에도 텔레그램 메시지 길이 제한을 넘지 않는다.
    while len(text) > 4000:
        end = text.rfind("\n", 0, 4000)
        if end <= 0:
            end = 4000
        await message.reply_text(text[:end])
        text = text[end:].lstrip("\n")
    if text:
        await message.reply_text(text)


def owner_only(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id != OWNER_ID or update.message is None:
            return
        try:
            text = await func(context)
        except (ValueError, toss.ApiError) as exc:
            text = f"오류: {exc}"
        except (OSError, KeyError, TypeError, ArithmeticError):
            logger.exception("설정 처리 또는 계산 실패")
            text = "설정을 처리하지 못했습니다. config.json과 실행 로그를 확인해 주세요."
        await reply(update.message, text)

    return wrapper


def parse_number(text: str):
    # 잘못된 쉼표 위치로 예산이 달라지는 것을 막는다.
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        raise ValueError("숫자 형식이 올바르지 않습니다.")
    value = Decimal(text.replace(",", ""))
    if value == value.to_integral_value():
        return int(value)
    # 설정 파일에는 JSON 숫자로 정확히 복원할 수 있는 값만 기록한다.
    number = float(value)
    if Decimal(str(number)) != value:
        raise ValueError("소수점 자릿수를 줄여 주세요.")
    return number


def parse_budget(args, command):
    if len(args) != 1:
        raise ValueError(f"사용법: /{command} 500000")
    value = parse_number(args[0])
    if value <= 0:
        raise ValueError("월 예산은 0보다 커야 합니다.")
    return value


def parse_ratio(text):
    value = parse_number(text)
    if not 0 <= value <= 100:
        raise ValueError("종목 비율은 0부터 100 사이여야 합니다.")
    return value


def find_stock(stocks, code):
    for stock in stocks:
        if stock["code"] == code.upper():
            return stock
    raise ValueError(f"포트폴리오에 {code} 종목이 없습니다.")


def save_portfolio(data, message):
    config.save_config(data)
    return f"{message}\n\n{report.settings(data)}"


async def register_commands(application: Application) -> None:
    # 본인과 봇의 개인 채팅에만 명령어를 등록한다.
    commands = [BotCommand(name, description) for name, description, _, _ in COMMANDS]
    try:
        await application.bot.set_my_commands(
            commands, scope=BotCommandScopeChat(chat_id=OWNER_ID)
        )
    except TelegramError as exc:
        logger.warning("명령어 등록 실패. /start로 다시 시도할 수 있습니다. %s", exc)


@owner_only
async def start(context):
    await register_commands(context.application)
    lines = ["사용 가능한 명령어\n"]
    for name, description, example, _ in COMMANDS:
        usage = f"/{name} {example}" if example else f"/{name}"
        lines.append(f"{usage} - {description}")
    return "\n".join(lines)


@owner_only
async def show(context):
    return report.settings(config.load_config())


@owner_only
async def budget(context):
    value = parse_budget(context.args, "budget")
    data = config.load_config()
    data["budget"] = value
    config.save_config(data)
    return f"월 예산을 {report.won(value)}으로 변경했습니다."


@owner_only
async def period(context):
    if len(context.args) != 1 or context.args[0].lower() not in PERIOD_LABEL:
        raise ValueError("사용법: /period daily 또는 weekly 또는 monthly")
    value = context.args[0].lower()
    data = config.load_config()
    data["period"] = value
    config.save_config(data)
    return f"투자 주기를 {PERIOD_LABEL[value]}로 변경했습니다."


@owner_only
async def add(context):
    if len(context.args) < 2:
        raise ValueError("사용법: /add 005930 50 또는 /add 삼성전자 005930 50")
    *words, code, weight = context.args
    code = code.upper()
    weight = parse_ratio(weight)
    data = config.load_config()
    if any(stock["code"] == code for stock in data["portfolio"]):
        raise ValueError(f"{code}는 이미 포트폴리오에 있습니다.")

    # 별칭을 직접 입력한 경우에도 종목 코드가 유효한지 먼저 확인한다.
    name = await asyncio.to_thread(toss.stock_name, code)
    if words:
        name = " ".join(words)
    data["portfolio"].append({"name": name, "code": code, "ratio": weight})
    return save_portfolio(data, f"{name} ({code}) 추가 완료")


@owner_only
async def remove(context):
    if len(context.args) != 1:
        raise ValueError("사용법: /remove 005930")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    data["portfolio"].remove(stock)
    return save_portfolio(data, f"{report.label(stock)} 삭제 완료")


@owner_only
async def ratio(context):
    if len(context.args) != 2:
        raise ValueError("사용법: /ratio 005930 60")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    stock["ratio"] = parse_ratio(context.args[1])
    return save_portfolio(data, f"{report.label(stock)} 비율 변경 완료")


@owner_only
async def rename(context):
    if len(context.args) < 2:
        raise ValueError("사용법: /rename 005930 새 이름")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    stock["name"] = " ".join(context.args[1:])
    return save_portfolio(data, f"{report.label(stock)} 이름 변경 완료")


@owner_only
async def reset(context):
    # 확인은 요청한 채팅에서 한 번만 유효하며 대상 목록이 바뀌면 무효화한다.
    pending = context.chat_data.pop("pending_reset", None)
    if context.args == ["취소"]:
        return "초기화를 취소했습니다."
    data = config.load_config()
    stocks = data["portfolio"]
    if not stocks:
        return "등록된 종목이 없습니다."
    if not context.args:
        context.chat_data["pending_reset"] = (monotonic() + 60, stocks)
        return (
            f"등록된 종목 {len(stocks)}개를 모두 삭제할까요? 월 예산과 투자 주기는 유지됩니다.\n"
            "60초 안에 아래 명령어 중 하나를 보내 주세요.\n/reset 확인\n/reset 취소"
        )
    if context.args != ["확인"]:
        raise ValueError("사용법: /reset, /reset 확인, /reset 취소")
    if not pending or monotonic() >= pending[0] or pending[1] != stocks:
        return "유효한 초기화 요청이 없습니다. /reset 명령어로 다시 요청해 주세요."
    data["portfolio"] = []
    config.save_config(data)
    return "종목을 모두 삭제했습니다. 월 예산과 투자 주기는 유지했습니다."


async def fetch_prices(data):
    codes = [stock["code"] for stock in data["portfolio"]]
    return await asyncio.to_thread(toss.get_prices, codes)


@owner_only
async def price(context):
    data = config.load_config()
    quotes = await fetch_prices(data)
    return report.prices(data["portfolio"], quotes)


async def investment_report(data, preview=False):
    now = datetime.now(KST)
    count = investment_count(data["period"], now.year, now.month)
    amounts = allocate(data, count)
    quotes = await fetch_prices(data)
    rate = None
    if any(quote.currency == "USD" for quote in quotes.values()):
        try:
            rate = await asyncio.to_thread(toss.usd_rate)
        except (toss.ApiError, ValueError):
            logger.warning("환율 조회 실패. 원화 종목만 계산합니다.")
    return report.investment(data, now, count, amounts, quotes, rate, preview)


@owner_only
async def invest(context):
    return await investment_report(config.load_config())


@owner_only
async def preview(context):
    # 복사본에만 임시 예산을 적용한다. 기존 설정은 저장하지 않는다.
    value = parse_budget(context.args, "preview")
    return await investment_report({**config.load_config(), "budget": value}, preview=True)


# 명령어 목록, /start 사용 예시, 실제 처리 함수를 한 곳에서 관리한다.
COMMANDS = (
    ("invest", "이번 달 1회 매수 수량과 예상 잔액 계산", "", invest),
    ("price", "등록한 종목의 현재가 조회", "", price),
    ("preview", "월 예산을 임시로 바꿔 계산", "2000000", preview),
    ("show", "현재 예산과 포트폴리오 확인", "", show),
    ("budget", "월 투자 예산 변경", "500000", budget),
    ("period", "투자 주기 변경 (daily / weekly / monthly)", "weekly", period),
    ("add", "종목 추가 (이름 생략 가능, 코드, 비율)", "005930 50", add),
    ("remove", "종목 삭제 (코드)", "005930", remove),
    ("ratio", "종목 비율 변경 (코드 비율)", "005930 60", ratio),
    ("rename", "종목 이름 변경 (코드 새 이름)", "005930 삼성전자", rename),
    ("reset", "확인 후 등록한 종목 전체 삭제", "", reset),
    ("start", "명령어 목록과 사용 예시 보기", "", start),
)


def run_bot():
    app = Application.builder().token(BOT_TOKEN).post_init(register_commands).build()
    for name, _, _, handler in COMMANDS:
        app.add_handler(CommandHandler(name, handler))
    app.run_polling()
