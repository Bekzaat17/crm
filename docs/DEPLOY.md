# RehubPro CRM на рабочем сервере

Сценарий для **новой установки** на Ubuntu 24.04 с Bash, Python 3.12, системным Node.js 24 LTS с npm, PostgreSQL 16, Nginx и systemd. Нужны sudo, отдельный домен, действующий сертификат с автообновлением и SMTP с STARTTLS. Замените `crm.example.com` во всех примерах. Для существующей CRM переходите к разделу «Обновление».

Схема рассчитана на прямой доступ к Nginx без внешнего прокси. Наружу нужны 80 и 443, доступ к SSH ограничьте администраторами. Порты 3100, 8100 и 5432 остаются локальными. Если сервер общий с RehubPro, сохраните его конфигурацию, проверьте свободные порты и используйте отдельные каталог, пользователя, БД и виртуальный хост. Скрипты `setup.sh` и `dev.sh` предназначены для разработки. Docker Compose из корня запускает только локальную БД.

## 1. Подготовка

На сервере под своим пользователем с sudo выполните следующие команды. Node.js должен быть установлен системно и доступен службе без nvm.

```bash
sudo apt update
sudo apt install -y python3-venv python3-dev build-essential libpq-dev postgresql nginx zip curl rsync
sudo systemctl enable --now postgresql
sudo adduser --system --group --home /srv/rehubpro-crm rehubcrm
sudo -u rehubcrm /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin node -v
npm -v
sudo ss -lntp | grep -E ':(3100|8100|5432) ' || true
```

Скопируйте текущий каталог проекта, включая `deploy/` и изменения расширения. Например, **с компьютера** из корня `rehubpro-crm` отправьте исходники в новую пустую папку своего SSH-пользователя. Замените имя и адрес сервера.

```bash
rsync -az --exclude='.git' --exclude='.env*' --exclude='.local' --exclude='.venv' \
  --exclude='node_modules' --exclude='.next' --exclude='dist' --exclude='downloads' \
  --exclude='*.sqlite3*' --exclude='__pycache__' --exclude='media' --exclude='.run' \
  --exclude='*.key' --exclude='*.pem' --exclude='license.json' \
  ./ admin@server:crm-source/
```

Снова на сервере, из домашнего каталога SSH-пользователя выполните следующие команды. При любой ошибке остановитесь и исправьте её до следующего шага.

```bash
sudo rsync -a --chown=rehubcrm:rehubcrm ~/crm-source/ /srv/rehubpro-crm/
cd /srv/rehubpro-crm
sudo -u rehubcrm -H python3 -m venv .venv
sudo -u rehubcrm -H .venv/bin/pip install -r backend/requirements.txt
sudo -u postgres createuser --pwprompt rehubpro_crm
sudo -u postgres createdb --owner=rehubpro_crm rehubpro_crm
```

При запросе задайте уникальный пароль БД и сохраните в менеджере паролей. Для уже существующей роли и базы пропустите создание и проверьте владельца.

## 2. Настройки и ключи

В корне проекта создайте новый файл с постоянными ключами. Режим `x` защищает существующий файл от перезаписи. Замените домен, почтовые параметры, пароль БД и данные первого администратора через редактор. Для паролей удобно использовать длинные случайные строки из букв, цифр, дефиса и подчёркивания.

```bash
sudo -u rehubcrm -H .venv/bin/python - <<'PY'
import os, secrets
from cryptography.fernet import Fernet
os.umask(0o077)
with open(".env", "x") as f:
    f.write(f"""CRM_DEBUG=0
CRM_SECRET_KEY={secrets.token_urlsafe(64)}
CRM_INTEGRATION_KEY={Fernet.generate_key().decode()}
CRM_ALLOWED_HOSTS=crm.example.com
CRM_FRONTEND_URL=https://crm.example.com
CRM_TRUSTED_ORIGINS=https://crm.example.com
CRM_TRUSTED_PROXIES=127.0.0.1
CRM_DB_ENGINE=postgres
CRM_DB_HOST=127.0.0.1
CRM_DB_PORT=5432
CRM_DB_NAME=rehubpro_crm
CRM_DB_USER=rehubpro_crm
CRM_DB_PASSWORD=CHANGE_ME
CRM_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
CRM_EMAIL_HOST=smtp.example.com
CRM_EMAIL_PORT=587
CRM_EMAIL_TLS=1
CRM_EMAIL_USER=crm@example.com
CRM_EMAIL_PASSWORD=CHANGE_ME
CRM_FROM_EMAIL=RehubPro CRM <crm@example.com>
CRM_SUPERUSER_EMAIL=admin@example.com
CRM_SUPERUSER_PASSWORD=CHANGE_ME
""")
PY
sudoedit /srv/rehubpro-crm/.env
sudo -u rehubcrm grep -nE 'CHANGE_ME|example[.]com' .env | cut -d= -f1
```

Последняя команда должна дать пустой вывод. Храните зашифрованную копию файла отдельно от базы. При потере `CRM_INTEGRATION_KEY` старые зашифрованные данные станут недоступны. Не загружайте файл в Git. Не применяйте `source .env`, настройки читает Django через python-dotenv.

## 3. Сборка и первая учётная запись

Все команды ниже выполняются на сервере из `/srv/rehubpro-crm`.

```bash
sudo -u rehubcrm -H .venv/bin/python backend/manage.py check --deploy
sudo -u rehubcrm -H bash deploy/build.sh
sudo -u rehubcrm -H .venv/bin/python backend/manage.py migrate --noinput
sudo -u rehubcrm -H .venv/bin/python backend/manage.py ensure_superuser
sudoedit /srv/rehubpro-crm/.env
```

После создания администратора удалите строку `CRM_SUPERUSER_PASSWORD` из файла. Сохраните пароль в менеджере паролей. Предупреждения Django W002 и W004 относятся к заголовкам, которые задаёт приложенный Nginx. Проверьте их по HTTPS после запуска. Остальные предупреждения разберите перед открытием доступа. Сборка использует `CRM_FRONTEND_URL` для Chrome и помещает ZIP в сборку сайта. При смене домена повторите сборку.

## 4. Службы и HTTPS

```bash
sudo install -m 644 deploy/rehub-crm@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rehub-crm@{api,web,worker,monitor}.service
sudo systemctl is-active rehub-crm@{api,web,worker,monitor}.service
```

Должны появиться четыре строки `active`. Worker обрабатывает очередь, monitor следит за её состоянием. Для диагностики используйте, например, `sudo journalctl -u rehub-crm@api -n 50 --no-pager`.

Укажите реальный домен. Перед включением сайта проверьте DNS и наличие сертификата. Если сертификат хранится в другом месте, исправьте оба пути в конфигурации. Если для домена уже есть серверный блок, объедините настройки в нём без создания дубля.

```bash
DOMAIN=crm.example.com
sudo ls "/etc/letsencrypt/live/$DOMAIN/"{fullchain,privkey}.pem
sed "s/crm.example.com/$DOMAIN/g" deploy/nginx.conf | sudo tee /etc/nginx/sites-available/rehub-crm >/dev/null
sudo ln -s /etc/nginx/sites-available/rehub-crm /etc/nginx/sites-enabled/rehub-crm
sudo nginx -t && sudo systemctl reload nginx
```

Nginx передаёт API напрямую в Gunicorn с признаком HTTPS и добавляет конечный слеш для форм и вебхуков. Если API возвращает бесконечный редирект, проверьте `X-Forwarded-Proto` и подключение от 127.0.0.1. Оставьте `CRM_DEBUG=0`.

## 5. Проверка перед допуском сотрудников

```bash
DOMAIN=crm.example.com
curl -fsS -D - -o /dev/null "https://$DOMAIN/api/auth/session/" | grep -Ei '^HTTP/|^strict-transport-security:|^x-frame-options:|^content-type:'
curl -fsS "https://$DOMAIN/downloads/extension.json"
curl -fsS "https://$DOMAIN/downloads/rehubpro-crm-extension.zip" | cmp - web/public/downloads/rehubpro-crm-extension.zip
sudo -u rehubcrm -H .venv/bin/python backend/manage.py migrate --check
sudo -u rehubcrm -H .venv/bin/python backend/manage.py queue_health
```

- Ожидайте HTTP 200, JSON, заголовки HSTS и X-Frame-Options, в метаданных расширения свой HTTPS-адрес. Успешный `cmp` ничего не выводит.
- Откройте `https://ваш-домен/login`, войдите, создайте тестовую компанию и пригласите сотрудника на контролируемый адрес. Проверьте доставку письма, вход по приглашению и создание тестовой заявки.
- В компании откройте **Расширение Chrome → Скачать расширение**. Распакуйте ZIP на компьютере менеджера. В `chrome://extensions` включите режим разработчика, нажмите «Загрузить распакованное расширение», выберите папку с manifest.json. Откройте расширение, войдите в CRM и проверьте тестовый чат. Папку сохраните.
- Проверьте автоматические резервные копии и восстановление в изолированной БД без запущенных обработчиков. Настройте контроль доступности сайта, ошибок служб, возраста очереди и срока сертификата.
- WhatsApp через [WAHA](WAHA.md), [передача в центр](INTEGRATION.md), [ИИ](review/AI_OPERATIONS.md), Telegram и Web Push настраиваются отдельно. Для опроса бота уведомлений нужен отдельный процесс `manage.py telegram_poll` с настроенным токеном.

## 6. Обновление

Запланируйте перерыв. Сохраните предыдущую версию кода, ключи и дамп. Пример создания дампа в домашнем каталоге администратора сервера приведён ниже.

```bash
cd /srv/rehubpro-crm
umask 077
backup="$HOME/rehub-crm-$(date +%Y%m%d-%H%M%S).dump"
sudo -u postgres pg_dump -Fc rehubpro_crm > "$backup" && pg_restore -l "$backup" >/dev/null
```

Проверьте восстановление и перенесите копию в защищённое хранилище вне сервера. Остановите службы через `sudo systemctl stop rehub-crm@{api,web,worker,monitor}.service`. Обновите исходники, сохранив рабочий `.env`. Повторите установку Python-зависимостей, `bash deploy/build.sh` от rehubcrm и миграции из шага 3. Повторите шаги 4–5 без повторного создания символьной ссылки. При сбое до миграций верните предыдущую сборку и зависимости. После миграций сначала проверьте совместимость старого кода со схемой. Восстановление дампа проводите в отдельную БД с проверкой возможной потери новых записей.

Справка по проверкам Django доступна в [руководстве по развёртыванию](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).
