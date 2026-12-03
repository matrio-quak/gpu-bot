#!/data/data/com.termux/files/usr/bin/bash
# Запуск бота на телефоне (Termux): проверка OLX каждые 10 минут.
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  echo "Вставь токен бота из BotFather и нажми Enter:"
  read -r TOKEN
  TOKEN="$(echo "$TOKEN" | tr -d '[:space:]')"
  printf "export TG_TOKEN='%s'\nexport TG_CHAT_ID='1557759769'\n" "$TOKEN" > .env
  chmod 600 .env
  . ./.env
  python - <<'EOF'
import os, urllib.parse, urllib.request, json
data = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT_ID"],
    "text": "✅ Бот подключён! Буду присылать выгодные видеокарты в Киеве."}).encode()
try:
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", data, timeout=30)
    print("Проверка Telegram: OK, сообщение отправлено")
except Exception as e:
    print("ОШИБКА Telegram:", e, "\nСкорее всего токен вставлен неправильно. Удали файл командой: rm ~/gpu-bot/.env и запусти снова.")
    raise SystemExit(1)
EOF
  [ $? -ne 0 ] && exit 1
fi

. ./.env
export BOT_LOOP=1
termux-wake-lock 2>/dev/null
echo "Бот запущен. Не закрывай Termux. Остановить: Ctrl+C"
while true; do
  git pull -q 2>/dev/null
  START=$(date +%s)
  python olx_gpu_bot.py
  # если бот упал сразу — подождать минуту, чтобы не крутиться впустую
  [ $(( $(date +%s) - START )) -lt 60 ] && sleep 60
  echo "Новый цикл... ($(date +%H:%M))"
done
