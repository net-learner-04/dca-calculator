#!/usr/bin/env bash
set -euo pipefail
umask 077

fail() {
    printf '설치 실패: %s\n' "$*" >&2
    exit 1
}

(( $# <= 1 )) || fail "사용법: sudo ./setup.sh"
case ${1:-} in
    -h|--help)
        printf '사용법: sudo ./setup.sh\n가상환경과 .env를 준비한 뒤 DCA 봇을 systemd에 등록합니다.\n'
        exit 0 ;;
    "") ;;
    *) fail "사용법: sudo ./setup.sh" ;;
esac

[[ $(uname -s) == Linux && -d /run/systemd/system ]] || fail "systemd로 실행 중인 Linux가 필요합니다."
(( EUID == 0 )) || fail "sudo ./setup.sh 명령어로 실행해 주세요."
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
project=$(pwd -P)
service=dca-calculator.service
unit=/etc/systemd/system/$service
python="$project/.venv/bin/python"

# systemd 설정에 경로를 그대로 넣을 수 없는 문자는 미리 검사한다.
case "$project" in
    *[[:cntrl:]]*|*'"'*|*'\'*|*'$'*|*'%'*|*[[:space:]]) fail "프로젝트 경로의 특수 문자를 확인해 주세요." ;;
esac
for cmd in python3 systemctl stat mktemp install; do
    command -v "$cmd" >/dev/null || fail "$cmd 명령어가 필요합니다."
done
for path in .env config.json .venv; do
    [[ ! -L $path ]] || fail "$path 심볼릭 링크를 확인해 주세요."
done
for file in main.py config.py telegram_bot.py calculate.py report.py toss.py requirement.txt; do
    [[ -f $file ]] || fail "필수 파일이 없습니다. $file"
done

# 서비스 파일만 관리자가 등록하고, 의존성과 설정은 프로젝트 소유자 권한으로 만든다.
uid=$(stat -c %u .)
if [[ -n ${SUDO_UID:-} && $SUDO_UID != 0 && $uid != "$SUDO_UID" ]]; then
    fail "프로젝트 소유자 계정에서 sudo ./setup.sh를 실행해 주세요."
fi
owner=$(id -nu "$uid") || fail "프로젝트 소유자를 찾을 수 없습니다."
as_owner=()
if (( uid != 0 )); then
    command -v runuser >/dev/null || fail "runuser 명령어가 필요합니다."
    as_owner=(runuser -u "$owner" --)
fi

# 다른 경로의 봇이나 같은 이름의 기존 서비스를 덮어쓰지 않는다.
fragment=$(systemctl show -p FragmentPath --value "$service") ||
    [[ $? == 4 && -z $fragment ]] || fail "서비스 조회 실패"
if [[ -L $unit || ( -n $fragment && $fragment != "$unit" ) ]]; then
    fail "다른 서비스가 이미 $service 이름을 사용 중입니다."
fi
if [[ -e $unit ]]; then
    grep -Fxq '# Managed by dca-calculator/setup.sh' "$unit" &&
        grep -Fxq "WorkingDirectory=$project" "$unit" &&
        grep -Fxq "User=$uid" "$unit" || fail "기존 $unit의 경로와 실행 계정을 확인해 주세요."
fi

printf '가상환경 준비 중 (%s)\n' "$owner"
system_python=$(type -P python3)
py_version=$("$system_python" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])')
if [[ ! -x $python ]]; then
    "${as_owner[@]}" "$system_python" -I -m venv .venv || fail "Python 3의 venv 패키지를 확인해 주세요."
fi
"${as_owner[@]}" "$python" -I -c '
import sys
if sys.version_info < (3, 9):
    sys.exit("Python 3.9 이상이 필요합니다.")
if "%d.%d" % sys.version_info[:2] != sys.argv[1]:
    sys.exit("기존 .venv와 시스템 Python 버전이 다릅니다. .venv를 백업하고 다시 설치해 주세요.")
' "$py_version"
"${as_owner[@]}" "$python" -I -m pip install --disable-pip-version-check -r requirement.txt

# systemd가 홈 폴더의 실행 파일을 직접 열지 않도록 시스템 Python으로 시작한다.
# 패키지 검색 경로는 WorkingDirectory 기준이며 배포판별 lib와 lib64를 모두 지원한다.
packages=".venv/lib/python$py_version/site-packages:.venv/lib64/python$py_version/site-packages"
"${as_owner[@]}" env PYTHONPATH="$packages" "$system_python" -S -c \
    'import dotenv, requests, telegram.ext; from zoneinfo import ZoneInfo; ZoneInfo("Asia/Seoul")' ||
    fail "서비스 계정에서 Python 패키지를 불러올 수 없습니다."

# 실제 봇과 같은 dotenv 파서를 사용한다. 인증 값은 셸 명령행에 전달하지 않는다.
"${as_owner[@]}" "$python" -I -c "$(cat <<'PY'
import getpass
import json
import os
import re
import sys
import warnings
from pathlib import Path
from tempfile import NamedTemporaryFile
from dotenv import dotenv_values, set_key

if not os.access(".", os.W_OK):
    sys.exit("프로젝트 폴더에 설정을 저장할 수 없습니다.")
config = Path("config.json")
if config.exists():
    with config.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or not isinstance(data.get("portfolio"), list):
        sys.exit("기존 config.json의 포트폴리오를 확인해 주세요.")

env = Path(".env")
old = dotenv_values(env, interpolate=False) if env.exists() else {}
warnings.simplefilter("error", getpass.GetPassWarning)


def ask(key, hidden=False):
    previous = old.get(key)
    prompt = key + (" (Enter로 유지)" if previous else "") + ": "
    while True:
        value = (getpass.getpass(prompt) if hidden else input(prompt)).strip() or previous
        if not value or not value.strip():
            print("값을 입력해 주세요.")
        elif key == "TELEGRAM_OWNER_ID" and not re.fullmatch(r"[1-9][0-9]*", value):
            print("본인의 텔레그램 숫자 ID를 입력해 주세요.")
        elif key == "TELEGRAM_BOT_TOKEN" and not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", value):
            print("BotFather에서 받은 토큰 형식을 확인해 주세요.")
        else:
            return value


try:
    values = {
        "TOSS_CLIENT_ID": ask("TOSS_CLIENT_ID"),
        "TOSS_CLIENT_SECRET": ask("TOSS_CLIENT_SECRET", hidden=True),
        "TELEGRAM_BOT_TOKEN": ask("TELEGRAM_BOT_TOKEN", hidden=True),
        "TELEGRAM_OWNER_ID": ask("TELEGRAM_OWNER_ID"),
    }
except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
    sys.exit("\n입력이 취소되었습니다. 대화형 터미널에서 다시 실행해 주세요.")

# 기존 주석과 별도 설정은 유지하고 네 항목을 모두 확인한 뒤 한 번에 교체한다.
with NamedTemporaryFile(dir=".", prefix=".env.", delete=False) as file:
    temp = Path(file.name)
try:
    if env.exists():
        temp.write_bytes(env.read_bytes())
    for key, value in values.items():
        if old.get(key) != value:
            set_key(str(temp), key, value)
    saved = dotenv_values(temp)
    if any(saved.get(key) != value for key, value in values.items()):
        sys.exit(".env 값을 정확히 저장할 수 없습니다. 입력한 특수 문자를 확인해 주세요.")
    temp.chmod(0o600)
    temp.replace(env)
finally:
    temp.unlink(missing_ok=True)
print(".env 설정 완료")
PY
)"

tmp=$(mktemp)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp" <<EOF
# Managed by dca-calculator/setup.sh
[Unit]
Description=DCA Calculator Telegram Bot
Wants=network-online.target
After=network-online.target

[Service]
Type=exec
User=$uid
WorkingDirectory=$project
Environment="PYTHONPATH=$packages"
ExecStart="$system_python" -S -u main.py
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ReadWritePaths="$project"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

install -m 0644 "$tmp" "$unit"
systemctl daemon-reload
systemctl enable "$service"
systemctl restart "$service" ||
    fail "실행 실패. sudo journalctl -u $service -n 20 --no-pager -l 명령어로 확인해 주세요."
sleep 2
systemctl is-active --quiet "$service" || fail "시작 실패. journalctl -u $service -n 50 명령어로 로그를 확인해 주세요."
printf '등록 및 시작 완료. 재부팅 후에도 자동 실행됩니다.\n'
printf '상태 확인  sudo systemctl status %s\n로그 확인  sudo journalctl -u %s -f\n' "$service" "$service"
