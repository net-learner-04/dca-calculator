import asyncio
import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal
from functools import wraps
from time import monotonic
from zoneinfo import ZoneInfo

from telegram import BotCommand, BotCommandScopeChat, MessageEntity, Update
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


def headings(text: str) -> list[MessageEntity]:
    # 각 문단의 첫 줄만 강조한다. 사용자 입력은 마크업 없이 원문 그대로 전송한다.
    entities = []
    for match in re.finditer(r"(?:\A|\n\n)([^\n]+)", text):
        # 텔레그램의 위치 단위는 UTF-16이다. 종목명에 특수 문자가 있어도 위치를 맞춘다.
        offset = len(text[:match.start(1)].encode("utf-16-le")) // 2
        length = len(match[1].encode("utf-16-le")) // 2
        entities.append(MessageEntity(MessageEntity.BOLD, offset, length))
    return entities


async def reply(message, text: str) -> None:
    # 긴 결과는 종목 단위로 나누고, 한 문단 자체가 긴 경우에만 줄 단위로 나눈다.
    while text:
        # 짧은 시세 목록도 한 메시지에 제목이 너무 많이 몰리지 않게 한다.
        paragraphs = text[:4001].split("\n\n", 80)
        if len(paragraphs) > 80:
            end = len("\n\n".join(paragraphs[:80]))
        elif len(text) > 4000:
            end = text.rfind("\n\n", 0, 4001)
            if end <= 0:
                end = text.rfind("\n", 0, 4001)
            if end <= 0:
                end = 4000
        else:
            end = len(text)
        part = text[:end].rstrip("\n")
        if part:
            await message.reply_text(part, entities=headings(part))
        text = text[end:].lstrip("\n")


def owner_only(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id != OWNER_ID or update.message is None:
            return
        try:
            text = await func(context)
        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError):
            logger.exception("설정 형식 확인 실패")
            text = "config.json의 형식을 확인해 주세요."
        except (ValueError, toss.ApiError) as exc:
            # 사용법과 조회 실패 사유는 그대로 전달한다.
            text = str(exc)
        except OSError:
            logger.exception("설정 파일 접근 실패")
            text = "설정 파일에 접근할 수 없습니다.\nconfig.json의 위치와 권한을 확인해 주세요."
        except ArithmeticError:
            logger.exception("투자금 계산 실패")
            text = "투자금을 계산할 수 없습니다.\n월 예산과 종목별 비율을 확인해 주세요."
        await reply(update.message, text)

    return wrapper


def parse_number(text: str, hint: str):
    # 잘못된 쉼표 위치로 예산이 달라지는 것을 막는다.
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        raise ValueError(hint)
    value = Decimal(text.replace(",", ""))
    if value == value.to_integral_value():
        return int(value)
    # 설정 파일에는 JSON 숫자로 정확히 복원할 수 있는 값만 기록한다.
    number = float(value)
    if Decimal(str(number)) != value:
        raise ValueError("소수점 자릿수를 줄여 주세요.")
    return number


def parse_budget(args, command):
    usage = f"사용법\n/{command} 500000"
    if len(args) != 1:
        raise ValueError(usage)
    value = parse_number(args[0], f"월 예산은 원 단위 숫자로 입력해 주세요.\n\n{usage}")
    if value <= 0:
        raise ValueError("월 예산은 0보다 커야 합니다.")
    return value


def parse_ratio(text):
    value = parse_number(text, "비율은 % 기호 없이 숫자만 입력해 주세요.\n예시  60 또는 12.5")
    if not 0 <= value <= 100:
        raise ValueError("종목 비율은 0부터 100 사이여야 합니다.")
    return value


def find_stock(stocks, code):
    for stock in stocks:
        if stock["code"] == code.upper():
            return stock
    raise ValueError(f"등록되지 않은 종목 코드입니다. ({code})\n/show 명령어로 종목 코드를 확인해 주세요.")


def save_portfolio(data, message):
    config.save_config(data)
    return report.settings(data, title=message)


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
    sections = []
    for title, commands in COMMAND_GROUPS.items():
        lines = [title]
        for name, description, example, _ in commands:
            usage = f"/{name} {example}" if example else f"/{name}"
            lines.append(f"{description}  {usage}")
            if name == "period":
                lines.append("매일 daily · 매주 weekly · 매월 monthly")
        sections.append("\n".join(lines))
    sections.append(
        "입력 방법\n"
        "항목은 공백으로 구분해 주세요.\n"
        "비율은 % 없이 숫자만 입력합니다.\n"
        "예시  /add 삼성전자 005930 50"
    )
    return "\n\n".join(sections)


@owner_only
async def show(context):
    return report.settings(config.load_config())


@owner_only
async def budget(context):
    value = parse_budget(context.args, "budget")
    data = config.load_config()
    data["budget"] = value
    config.save_config(data)
    return f"월 예산 변경\n{report.won(value)}"


@owner_only
async def period(context):
    if len(context.args) != 1 or context.args[0].lower() not in PERIOD_LABEL:
        raise ValueError("사용법\n매일  /period daily\n매주  /period weekly\n매월  /period monthly")
    value = context.args[0].lower()
    data = config.load_config()
    data["period"] = value
    config.save_config(data)
    return f"투자 주기 변경\n{PERIOD_LABEL[value]}"


@owner_only
async def add(context):
    if len(context.args) < 2:
        raise ValueError(
            "사용법\n/add 005930 50\n종목 코드와 비율은 공백으로 구분해 주세요.\n\n"
            "이름을 직접 지정할 때\n/add 삼성전자 005930 50"
        )
    *words, code, weight = context.args
    code = code.upper()
    weight = parse_ratio(weight)
    data = config.load_config()
    if any(stock["code"] == code for stock in data["portfolio"]):
        raise ValueError(f"이미 등록된 종목입니다. ({code})\n비율 변경은 /ratio 명령어를 사용해 주세요.")

    # 별칭을 직접 입력한 경우에도 종목 코드가 유효한지 먼저 확인한다.
    name = await asyncio.to_thread(toss.stock_name, code)
    if words:
        name = " ".join(words)
    data["portfolio"].append({"name": name, "code": code, "ratio": weight})
    return save_portfolio(data, f"종목 추가 · {name} ({code})")


@owner_only
async def remove(context):
    if len(context.args) != 1:
        raise ValueError("사용법\n/remove 005930")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    data["portfolio"].remove(stock)
    return save_portfolio(data, f"종목 삭제 · {report.label(stock)}")


@owner_only
async def ratio(context):
    if len(context.args) != 2:
        raise ValueError("사용법\n/ratio 005930 60")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    stock["ratio"] = parse_ratio(context.args[1])
    return save_portfolio(data, f"비율 변경 · {stock['name']} {stock['ratio']}%")


@owner_only
async def rename(context):
    if len(context.args) < 2:
        raise ValueError("사용법\n/rename 005930 새 이름")
    data = config.load_config()
    stock = find_stock(data["portfolio"], context.args[0])
    stock["name"] = " ".join(context.args[1:])
    return save_portfolio(data, f"이름 변경 · {report.label(stock)}")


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
            f"등록된 종목 {len(stocks)}개를 모두 삭제할까요?\n"
            "월 예산과 투자 주기는 유지됩니다.\n\n"
            "60초 안에 선택해 주세요.\n/reset 확인\n/reset 취소"
        )
    if context.args != ["확인"]:
        raise ValueError("사용법\n/reset\n/reset 확인\n/reset 취소")
    if not pending or monotonic() >= pending[0] or pending[1] != stocks:
        return "유효한 초기화 요청이 없습니다.\n/reset 명령어로 다시 요청해 주세요."
    data["portfolio"] = []
    config.save_config(data)
    return "종목을 모두 삭제했습니다.\n월 예산과 투자 주기는 유지했습니다."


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
COMMAND_GROUPS = {
    "조회와 계산": (
        ("invest", "매수 수량과 잔액 계산", "", invest),
        ("price", "종목별 현재가", "", price),
        ("preview", "예산 미리보기", "2000000", preview),
        ("show", "현재 설정", "", show),
    ),
    "투자 설정": (
        ("budget", "월 예산 변경", "500000", budget),
        ("period", "투자 주기 변경", "weekly", period),
    ),
    "종목 관리": (
        ("add", "종목 추가", "005930 50", add),
        ("ratio", "비율 변경", "005930 60", ratio),
        ("rename", "이름 변경", "005930 삼성전자", rename),
        ("remove", "종목 삭제", "005930", remove),
        ("reset", "확인 후 전체 종목 삭제", "", reset),
    ),
    "도움말": (
        ("start", "명령어와 입력 예시", "", start),
    ),
}
COMMANDS = tuple(command for group in COMMAND_GROUPS.values() for command in group)


def run_bot():
    app = Application.builder().token(BOT_TOKEN).post_init(register_commands).build()
    for name, _, _, handler in COMMANDS:
        app.add_handler(CommandHandler(name, handler))
    app.run_polling()
