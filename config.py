import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from dotenv import load_dotenv

CONFIG = Path(__file__).with_name("config.json")
load_dotenv(CONFIG.with_name(".env"))

TOSS_CLIENT_ID = os.getenv("TOSS_CLIENT_ID")
TOSS_CLIENT_SECRET = os.getenv("TOSS_CLIENT_SECRET")


def create_default_json() -> None:
    if not CONFIG.exists():
        save_config({"budget": 0, "period": "", "portfolio": []})


def load_config() -> dict:
    with CONFIG.open(encoding="utf-8") as file:
        data = json.load(file)

    # 이전 설정의 빈 종목을 걸러내고 영문 코드를 시세 응답과 같은 대문자로 맞춘다.
    data["portfolio"] = [
        {**stock, "code": stock["code"].upper()}
        for stock in data["portfolio"] if stock["code"]
    ]
    return data


def save_config(data: dict) -> None:
    # 쓰기 도중 오류가 나더라도 기존 설정이 손상되지 않게 한다.
    file = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=CONFIG.parent, prefix="config.json.", delete=False
    )
    temp = Path(file.name)
    try:
        with file:
            json.dump(data, file, indent=4, ensure_ascii=False, allow_nan=False)
        temp.replace(CONFIG)
    finally:
        temp.unlink(missing_ok=True)
