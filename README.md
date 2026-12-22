# DCA Calculator

토스증권 현재가를 기준으로 종목별 1회 투자금과 매수 가능 수량을 계산하는 개인용 텔레그램 봇입니다. 실제 주문은 실행하지 않습니다.

## Linux 서비스 등록

systemd를 사용하는 Linux에서 Python 3.9 이상과 `venv`를 준비합니다. 같은 봇을 터미널이나 tmux에서 이미 실행 중이라면 먼저 종료하세요. 프로젝트 소유자 계정으로 프로젝트 폴더에서 실행합니다.

```bash
sudo ./setup.sh
```

스크립트가 `.venv`에 패키지를 설치하고 아래 네 값을 순서대로 입력받아 프로젝트 폴더에 `.env`를 만듭니다. 시크릿과 봇 토큰은 화면에 표시되지 않습니다.

1. `TOSS_CLIENT_ID` — 토스증권 클라이언트 ID
2. `TOSS_CLIENT_SECRET` — 토스증권 클라이언트 시크릿
3. `TELEGRAM_BOT_TOKEN` — BotFather에서 받은 봇 토큰
4. `TELEGRAM_OWNER_ID` — 본인의 텔레그램 숫자 ID

입력을 마치면 `dca-calculator.service`가 프로젝트 소유자 권한으로 실행되고 재부팅 후에도 자동으로 시작됩니다. 서비스는 시스템 Python으로 `main.py`를 실행하고 프로젝트의 `.venv`에서 패키지를 불러옵니다. 설치 후에도 프로젝트 폴더를 유지하세요.

이전 버전에서 `.venv/bin/python` 실행 시 `203/EXEC`가 발생했다면 프로젝트 폴더에서 `git pull --ff-only` 후 `sudo ./setup.sh`를 다시 실행하세요. 새 서비스 설정은 스크립트를 다시 실행해야 적용됩니다.

코드 업데이트나 인증 정보 변경 후 같은 위치에서 `sudo ./setup.sh`를 다시 실행하면 됩니다. 기존 값은 Enter로 유지할 수 있습니다. `.env`는 소유자만 읽고 쓸 수 있도록 저장되며 기존 `config.json`은 유지됩니다.

| 작업 | 명령어 |
| --- | --- |
| 상태 확인 | `sudo systemctl status dca-calculator` |
| 실시간 로그 확인 | `sudo journalctl -u dca-calculator -f` |
| 재시작 | `sudo systemctl restart dca-calculator` |
| 중지 및 자동 시작 해제 | `sudo systemctl disable --now dca-calculator` |

## 직접 실행

프로젝트 폴더에서 필요한 패키지를 설치합니다.

```bash
python3 -m pip install -r requirement.txt
```

같은 폴더에 `.env` 파일을 만들고 아래 네 값을 설정합니다.

```dotenv
TOSS_CLIENT_ID=토스증권_클라이언트_ID
TOSS_CLIENT_SECRET=토스증권_클라이언트_시크릿
TELEGRAM_BOT_TOKEN=BotFather에서_받은_토큰
TELEGRAM_OWNER_ID=내_텔레그램_숫자_ID
```

```bash
python3 main.py
```

처음 실행하면 `config.json`에 빈 포트폴리오가 만들어집니다. 기존 예산과 종목은 유지됩니다. `.env`와 `config.json`은 Git에서 제외됩니다.

봇이 실행 중일 때 본인과 봇의 개인 채팅에서 `/`를 입력하면 명령어와 한국어 설명이 표시됩니다. 목록이 보이지 않으면 `/start`를 보내 다시 등록하세요.

## 빠른 시작

월 100만 원을 매주 두 종목에 60%, 40%로 나누는 예시입니다. 각 줄을 텔레그램에서 한 번씩 보냅니다.

```text
/budget 1000000
/period weekly
/add 005930 60
/add 000660 40
/invest
```

## 명령어

| 명령어 예시 | 기능 |
| --- | --- |
| `/start` | 명령어 목록과 사용 예시 보기 |
| `/show` | 월 예산, 투자 주기, 종목별 비율과 합계 확인 |
| `/price` | 등록 종목의 현재가 조회. 예산이나 비율 설정 전에도 사용 가능 |
| `/invest` | 이번 달 1회 매수 가능 수량, 예상 매수액, 잔액과 예산 사용률 계산 |
| `/preview 2000000` | 저장된 월 예산을 변경하지 않고 200만 원으로 계산 |
| `/budget 500000` | 월 투자 예산 변경 |
| `/period weekly` | 투자 주기 변경 (`daily`, `weekly`, `monthly`) |
| `/add 005930 60` | 종목 코드 확인 후 공식 종목명으로 추가. `/add 삼성전자 005930 60`처럼 표시할 이름을 직접 지정할 수도 있음 |
| `/rename 005930 삼성전자 보통주` | 저장된 종목의 표시 이름만 변경 |
| `/ratio 005930 70` | 종목 비율을 70%로 변경 |
| `/remove 005930` | 해당 종목 삭제 |
| `/reset` | 전체 종목 삭제 요청. 월 예산과 투자 주기는 유지 |

`/reset`을 보낸 뒤 같은 채팅에서 60초 안에 `/reset 확인`을 보내야 종목이 삭제됩니다. `/reset 취소`를 보내거나 대상 목록을 변경하면 이전 요청으로 삭제할 수 없습니다.

## 계산 기준

- 한국 시간 기준으로 이번 달 전체를 계산합니다. `daily`는 월~금의 일수, `weekly`는 월요일 수, `monthly`는 1회입니다. 평일인 휴장일도 포함합니다.
- `/invest`와 `/preview`는 비율 합계가 100%일 때 사용할 수 있습니다. 월 예산에 종목별 비율을 곱하고 투자 횟수로 나눕니다.
- 1회 배정액을 현재가(`lastPrice`)로 나눈 정수만큼 매수한다고 가정합니다. 0주인 종목은 1주를 사는 데 필요한 추가 금액을 표시합니다. 남은 금액은 다른 종목에 재배분하지 않습니다.
- 예산 사용률은 예상 매수액 합계를 1회 예산으로 나눈 값입니다. 시세 조회에 실패한 종목은 따로 표시하고 합계와 사용률은 계산 가능한 종목의 배정액만 기준으로 합니다.
- 달러 시세는 토스증권의 USD/KRW 참고 환율로 환산합니다. 수수료와 실제 체결가 차이는 반영하지 않습니다.
- 원화 금액은 표시할 때 원 미만을 버리고, 부족 금액은 원 단위로 올립니다. 수량은 표시 전 금액으로 계산합니다.

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `setup.sh` | 가상환경 설치, 인증 정보 입력 및 systemd 서비스 등록 |
| `main.py` | 초기 설정 생성 및 봇 실행 |
| `config.py` | 환경 변수와 로컬 설정 파일 관리 |
| `toss.py` | 토큰 재사용, 종목명과 현재가, 환율 조회 |
| `calculate.py` | 투자 횟수, 배정액, 수량과 잔액 계산 |
| `report.py` | 한국어 결과 메시지 구성 |
| `telegram_bot.py` | 본인 확인, 명령어 등록과 처리 |

토스증권 토큰은 유효기간 동안 메모리에서만 재사용하며, 인증이 거절되면 한 번 갱신합니다. API 규격은 토스증권의 [종목 정보](https://developers.tossinvest.com/docs/stock-info), [시세](https://developers.tossinvest.com/docs/market-data), [환율](https://developers.tossinvest.com/docs/market-info) 문서를 참고하세요.
