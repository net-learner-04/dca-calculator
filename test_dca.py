import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import BotCommandScopeChat
from telegram.error import BadRequest
from telegram.ext import Application

import calculate

# 실제 토큰이나 개인 설정 없이 테스트한다.
with patch.dict(os.environ, TELEGRAM_BOT_TOKEN="123:test", TELEGRAM_OWNER_ID="123"):
    import telegram_bot as bot


def sample_data():
    return {
        "budget": 100_000,
        "period": "monthly",
        "portfolio": [
            {"name": "가", "code": "A", "ratio": 29},
            {"name": "나", "code": "B", "ratio": 71},
        ],
    }


class CalculationTests(unittest.TestCase):
    def test_periods(self):
        data = sample_data()
        data["period"] = "weekly"
        # 2026년 5월에는 월요일이 4번, 금요일이 5번이다.
        self.assertEqual(calculate.investment_amount(data, 2026, 5)[0], 7250)
        self.assertEqual(calculate.investment_amount(data, 2026, 6)[0], 5800)
        data["period"] = "daily"
        self.assertEqual(calculate.investment_amount(data, 2026, 5)[0], Decimal(29000) / 21)

    @patch("calculate.config.get_access_token", return_value="test")
    @patch("calculate.get_current_price")
    def test_invalid_prices(self, get_prices, _token):
        data = sample_data()
        for price in (0, -1, "NaN", "Infinity", None):
            with self.subTest(price=price), self.assertRaises(ValueError):
                get_prices.return_value = {"result": [{"symbol": "A", "lastPrice": price}]}
                calculate.available_purchase(data["portfolio"], [Decimal(29000), Decimal(71000)])


class TelegramTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.update = SimpleNamespace(
            effective_user=SimpleNamespace(id=bot.OWNER_ID), message=AsyncMock()
        )
        self.application = SimpleNamespace(bot=AsyncMock())
        self.context = SimpleNamespace(application=self.application)

    async def test_command_menu(self):
        # 실제 봇을 실행하지 않고 시작 시 등록되는 명령어와 처리 함수를 비교한다.
        with patch.object(Application, "run_polling", autospec=True) as polling:
            bot.run_bot()
        app = polling.call_args.args[0]
        await app.post_init(self.application)
        register = self.application.bot.set_my_commands
        register.assert_awaited_once()
        self.assertEqual(register.call_args.kwargs["scope"], BotCommandScopeChat(bot.OWNER_ID))
        commands = register.call_args.args[0]
        names = {command.command for command in commands}
        expected = {"start", "show", "invest", "add", "remove", "ratio", "period", "budget"}
        self.assertEqual(names, expected)
        self.assertEqual(names, {name for h in app.handlers[0] for name in h.commands})
        for command in commands:
            self.assertRegex(command.description, "[가-힣]")

    async def test_start_retries_after_registration_failure(self):
        register = self.application.bot.set_my_commands
        register.side_effect = [BadRequest("Chat not found"), True]
        with self.assertLogs(bot.logger, level="WARNING"):
            await bot.register_commands(self.application)
        await bot.start(self.update, self.context)
        self.assertEqual(register.await_count, 2)
        self.assertIn("/budget 500000", self.update.message.reply_text.call_args.args[0])

    async def test_ignore_other_users(self):
        self.update.effective_user.id = bot.OWNER_ID + 1
        await bot.start(self.update, self.context)
        self.application.bot.set_my_commands.assert_not_awaited()
        self.update.message.reply_text.assert_not_awaited()

    @patch("calculate.config.load_config", side_effect=sample_data)
    @patch("calculate.config.get_access_token", return_value="test")
    @patch("calculate.get_current_price")
    async def test_invest(self, get_prices, _token, _config):
        # 첫 종목은 딱 1주, 두 번째 종목은 2주에 1원이 부족하다.
        get_prices.return_value = {"result": [
            {"symbol": "B", "lastPrice": "35500.5"},
            {"symbol": "A", "lastPrice": 29000},
        ]}
        with patch(
            "calculate.monthly_allocation_amount", wraps=calculate.monthly_allocation_amount
        ) as allocate:
            await bot.invest(self.update, self.context)
        allocate.assert_called_once()
        get_prices.assert_called_once_with("test", ["A", "B"])
        reply = self.update.message.reply_text.call_args.args[0]
        self.assertIn("29,000원 / 매수 가능: 1주", reply)
        self.assertIn("71,000원 / 매수 가능: 1주", reply)
