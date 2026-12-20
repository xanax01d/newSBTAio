<div align="center">

![BSAC Schedule Bot v2.0](pictures/readme_hero.png)

# 🎓 BSAC Schedule Bot `v2.0`

**Асинхронный Telegram-бот расписания Белорусской государственной академии связи (БГАС)**

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![aiogram](https://img.shields.io/badge/aiogram-3.x-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://docs.aiogram.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?style=for-the-badge&logo=redis&logoColor=white)](https://redis.io/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![Ruff](https://img.shields.io/badge/Lint-Ruff-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)
[![CI](https://img.shields.io/github/actions/workflow/status/xanax01d/newSBTAio/ci.yml?style=for-the-badge&logo=githubactions&label=CI)](https://github.com/xanax01d/newSBTAio/actions/workflows/ci.yml)

[Возможности](#-возможности) • [Архитектура](#-архитектура-и-бд) • [Команды](#-команды-бота) • [Деплой](#-быстрый-старт-docker-compose) • [Миграции](#-миграции-alembic) • [Переменные](#-переменные-окружения) • [Разработка](#-локальная-разработка-и-тесты)

</div>

---

## ✨ Возможности

### 📥 Автоматический парсинг `bsac.by`
| Отделение / Раздел | Источник | Формат | Парсер |
| :--- | :--- | :--- | :--- |
| **ВО Дневное** | `bsac.by/tasks/vo/do` | PDF | [`bsac_pdf.py`](src/sbt_bot/parser/bsac_pdf.py) (`pdfplumber`) |
| **ССО Дневное** | `bsac.by/tasks/sso/do` | `.xls` | [`bsac_xls.py`](src/sbt_bot/parser/bsac_xls.py) (`xlrd`) |
| **ВО Заочное** | `bsac.by/tasks/vo/zo` | `.xlsx` | [`bsac_xlsx.py`](src/sbt_bot/parser/bsac_xlsx.py) (`openpyxl`) |
| **Сессия и зачёты** | `bsac.by/students` | `.docx` | [`bsac_session.py`](src/sbt_bot/parser/bsac_session.py) (`zipfile` + XML) |

- **Разбор деталей занятия**: автоматическое выделение типа (`ЛК`, `ПЗ`, `ЛР`, `ЛК/ПЗ`, `Ф`), преподавателя и аудитории.
- **Умное обновление**: кэширование по `ETag` / `Last-Modified` (`304 Not Modified`) без лишней нагрузки на сайт.
- **Защита от сбоев (sanity-check)**: если парсер собрал менее `50%` групп или записей от текущего объёма в БД, обновление отменяется, а старое расписание сохраняется.

### 📅 Умный календарь и навигация
- **4-недельный учебный цикл**: точный расчёт недель `1–4` от **1 сентября** с автоматическим переносом воскресенья на понедельник следующей недели.
- **Праздники и переносы РБ**: учёт государственных праздников и официальных переносов рабочих дней ([`holidays.py`](src/sbt_bot/utils/holidays.py)).
- **Переключатель недель и дней**: быстрый переход между `Пн–Сб` и `1–4 нед` в карточках дня и всей недели.
- **Живой статус**: в просмотре «Сегодня» отображается текущая пара и время до звонка (`Сейчас 2 пара (до звонка 35 мин)`).

### 🎨 Персонализация, экспорт и уведомления
- **Настройки (`/settings`)**:
  - Выбор подгруппы (`Обе`, `1 п/г`, `2 п/г`) — скрывает пары чужой подгруппы.
  - Компактный или подробный режим карточек.
  - Подписка на **уведомления об изменениях** расписания группы после `/sync`.
  - **Утренний (`07:30`, Пн–Сб)** и **вечерний (`20:00`, Вс–Пт)** дайджесты.
- **Избранные группы**: до `3` групп с переключением в 1 тап.
- **Личные заметки (`/note`)**: прикрепление ДЗ/напоминаний к конкретному предмету прямо под парой.
- **Экспорт недели**:
  - `📥 В календарь` — генерация `.ics` (RFC 5545) для Google Calendar и Apple Calendar.
  - `🖼 Картинкой` — генерация PNG-сетки недели через `Pillow` (с поддержкой кириллицы `DejaVuSans`).

<div align="center">

![Пример PNG-карточки недели](pictures/readme_week_preview.png)

</div>

### 🔍 Поиск, справочники и беседы
- **Где преподаватель (`/teacher`)**: поиск всех пар преподавателя на текущей неделе (день, время, группа, аудитория).
- **Звонки и корпуса**: `/bells` (расписание 1–7 пар и перемен) и `/campus` (адреса `к.1`, `к.2`, `с/з` + автоподсказки под днём).
- **Привязка к беседе (`/bind`)**: закрепите группу за общим чатом одногруппников, чтобы `/today`, `/tomorrow` и `/week` работали прямо в беседе.
- **Inline-режим**: `@schedule_bsac_bot ПС641` в любом чате Telegram.
- **Репорты с капчей**: фруктовая капча в Redis FSM и отправка сообщений об ошибках в админ-чат.

---

## 🏗 Архитектура и БД

```mermaid
flowchart LR
    TG["Telegram Users & Groups"] <--> BOT["aiogram 3 (polling + inline)"]
    BOT <--> REDIS[("Redis 7\n(FSM & Captcha)")]
    BOT <--> REPO["Async Repositories\n(SQLAlchemy 2.0)"]
    REPO <--> PG[("PostgreSQL 16")]
    SCHED["APScheduler\n(Sync & Digests)"] --> SYNC["ScheduleSyncService"]
    SITE["bsac.by\n(PDF / XLS / XLSX / DOCX)"] --> SYNC
    SYNC --> REPO
    SYNC -.->|"Алерты изменений"| BOT
    SCHED -.->|"Дайджесты"| BOT
```

### Схема базы данных

```mermaid
flowchart LR
    subgraph SG["study_groups"]
        sg_id["id (PK)"]
        sg_name["name (UK)"]
        sg_meta["stage · course · is_active"]
    end

    subgraph SE["schedule_entries"]
        se_id["id (PK)"]
        se_gid["group_id (FK, CASCADE)"]
        se_slot["week_number · day_of_week · lesson_number · subgroup"]
        se_data["time_range · subject · lesson_type · teacher · auditorium"]
    end

    subgraph US["users"]
        u_id["id (PK, Telegram ID)"]
        u_grp["selected_group"]
        u_prefs["selected_subgroup · favorite_groups · compact_mode · notify_changes · digest_mode · is_banned"]
    end

    subgraph LN["lesson_notes"]
        ln_id["id (PK)"]
        ln_uid["user_id"]
        ln_grp["group_name"]
        ln_text["subject · note_text · updated_at"]
    end

    subgraph RP["reports"]
        rp_id["id (PK)"]
        rp_uid["user_id"]
        rp_grp["group_name"]
        rp_meta["day_name · created_at"]
    end

    subgraph SS["session_entries"]
        ss_id["id (PK)"]
        ss_grp["group_name"]
        ss_meta["kind · event_date · event_time · subject · teacher · auditorium"]
    end

    subgraph CB["chat_bindings"]
        cb_id["chat_id (PK)"]
        cb_grp["group_name"]
        cb_upd["updated_at"]
    end

    sg_id -->|"1 : N (FK)"| se_gid
    sg_name -.->|"группа"| u_grp
    sg_name -.->|"группа"| ss_grp
    sg_name -.->|"группа"| cb_grp
    sg_name -.->|"группа"| ln_grp
    u_id -->|"1 : N"| ln_uid
    u_id -->|"1 : N"| rp_uid
```

> Сплошная стрелка (`──▶`) — связь по ID/внешнему ключу (`CASCADE` для `schedule_entries`), пунктирная (`- -▶`) — логическая связь по названию группы (`study_groups.name`).

### Структура проекта

```text
newSBTAio/
├── .github/workflows/ci.yml       # GitHub Actions (pytest + ruff)
├── alembic/                       # Миграции БД (0001..0006)
├── pictures/                      # Баннеры меню (1..8.png) и графика README
├── src/sbt_bot/
│   ├── bot/
│   │   ├── handlers/              # start, menu, report, inline, admin
│   │   ├── keyboards/             # Inline-клавиатуры меню, настроек и капчи
│   │   ├── callbacks.py           # MenuCB, QuickCB, ReportCB, SettingsCB
│   │   ├── digest.py              # Утренние и вечерние рассылки
│   │   ├── middlewares.py         # DI сессии БД и проверка банов
│   │   └── states.py              # Состояния FSM
│   ├── db/
│   │   ├── base.py                # AsyncEngine & async_sessionmaker
│   │   ├── models.py              # 7 ORM-моделей SQLAlchemy 2.0
│   │   └── repositories.py        # User, Schedule, Session, ChatBinding, Note, Report
│   ├── parser/
│   │   ├── base.py                # Protocol ScheduleSource
│   │   ├── bsac_pdf.py            # ВО Дневное (PDF) + общий ETag-кэш
│   │   ├── bsac_xls.py            # ССО Дневное (.xls)
│   │   ├── bsac_xlsx.py           # ВО Заочное (.xlsx)
│   │   ├── bsac_session.py        # Сессии и зачёты (.docx)
│   │   └── service.py             # ScheduleSyncService (sanity-check + diff)
│   ├── utils/
│   │   ├── campus.py              # Справочник корпусов к.1 / к.2 / с/з
│   │   ├── captcha.py             # Фруктовая капча
│   │   ├── formatting.py          # HTML-карточки дня, недели, сессии, нагрузки
│   │   ├── holidays.py            # Праздники и переносы рабочих дней РБ
│   │   ├── ical.py                # Экспорт недели в .ics
│   │   ├── image_card.py          # Генератор PNG-таблицы недели (Pillow)
│   │   └── week.py                # 4-недельный цикл, статус пары, даты
│   ├── config.py                  # Настройки pydantic-settings
│   ├── logging_setup.py           # Логирование с ротацией
│   └── main.py                    # Точка входа, set_my_commands, polling + cron
├── tests/                         # 47 unit- и интеграционных тестов
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

---

## 🤖 Команды бота

### Для студентов и бесед
| Команда | Описание |
| :--- | :--- |
| `/start` | Главное меню, выбор ступени / курса / группы, избранные группы |
| `/today` | Расписание на сегодня (с учётом переносов и временем до звонка) |
| `/tomorrow` | Расписание на завтра |
| `/week` | Вся неделя (переключатель `1–4 нед`, `.ics`, PNG, нагрузка) |
| `/session [группа]` | Экзамены, консультации и зачёты |
| `/teacher <фамилия>` | Поиск всех пар преподавателя на текущей неделе |
| `/bells` | Расписание звонков (1–7 пары и перемены) |
| `/campus` | Адреса корпусов БГАС (`к.1`, `к.2`, `с/з`) |
| `/settings` | Настройки: подгруппа, компактный вид, дайджест и уведомления |
| `/note [предмет \| текст]` | Просмотр, добавление или удаление личной заметки к паре |
| `/bind <группа>` / `/unbind` | Привязать или отвязать группу в групповом чате |
| `/help` | Справка по всем командам |

> [!TIP]
> **Inline-режим**: в любом чате введите `@schedule_bsac_bot ПС641` — бот предложит отправить карточку на сегодня или на всю неделю. Для работы включите `/setinline` в `@BotFather`.

### Для администраторов (`ADMIN_IDS`)
| Команда | Описание |
| :--- | :--- |
| `/admin` | Панель статистики (пользователи, топ групп, последние репорты, кнопка синхронизации) |
| `/sync` | Принудительный парсинг всех источников `bsac.by` |
| `/ban <user_id>` / `/unban <user_id>` | Блокировка / разблокировка пользователя |
| `/sendlogs` | Отправка файла логов в чат |

---

## 🚀 Быстрый старт (Docker Compose)

1. **Клонируйте репозиторий и создайте `.env`**:
   ```bash
   git clone -b rework/v2 https://github.com/xanax01d/newSBTAio.git
   cd newSBTAio
   cp .env.example .env
   ```
   > [!IMPORTANT]
   > Заполните в `.env` актуальный `BOT_TOKEN` из `@BotFather`, список `ADMIN_IDS` и `REPORT_CHAT_ID`.

2. **Запустите стек (`bot` + `postgres` + `redis`)**:
   ```bash
   docker compose up -d --build
   ```
   Контейнер автоматически применит миграции (`alembic upgrade head`), установит команды меню Telegram и запустит первичную синхронизацию с `bsac.by`.

---

## 🗄 Миграции Alembic

| Ревизия | Описание |
| :--- | :--- |
| `0001_initial` | Базовые таблицы `users`, `study_groups`, `schedule_entries`, `reports` |
| `0002_add_lesson_type` | Поле `lesson_type` (`ЛК`, `ПЗ`, `ЛР`, `Ф`) в `schedule_entries` |
| `0003_add_user_subgroup` | Поле `selected_subgroup` (`0` / `1` / `2`) в `users` |
| `0004_add_user_notifications` | Поля `notify_changes`, `digest_mode`, `compact_mode` в `users` |
| `0005_phase6_features` | Поле `favorite_groups` в `users` + таблицы `chat_bindings` и `lesson_notes` |
| `0006_add_session_entries` | Таблица `session_entries` для экзаменов, консультаций и зачётов |

---

## ⚙️ Переменные окружения

| Переменная | По умолчанию | Описание |
| :--- | :--- | :--- |
| `BOT_TOKEN` | — | Токен Telegram-бота (обязательно) |
| `ADMIN_IDS` | `[]` | Список Telegram ID админов (`[123456, 789012]`) |
| `REPORT_CHAT_ID` | `None` | ID чата для отчётов об ошибках |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Строка подключения к PostgreSQL 16 |
| `REDIS_URL` | `redis://localhost:6379/0` | Строка подключения к Redis 7 |
| `BSAC_VO_URL` | `http://bsac.by/tasks/vo/do` | Страница расписания ВО (дневное, PDF) |
| `BSAC_VO_ZO_URL` | `http://bsac.by/tasks/vo/zo` | Страница расписания ВО (заочное, `.xlsx`) |
| `BSAC_SSO_URL` | `http://bsac.by/tasks/sso/do` | Страница расписания ССО (дневное, `.xls`) |
| `BSAC_SSO_ZO_URL` | `http://bsac.by/tasks/sso/zo` | Резервный URL ССО (заочное) |
| `PARSE_INTERVAL_MINUTES` | `180` | Интервал автообновления расписания (мин) |
| `TIMEZONE` | `Europe/Minsk` | Часовой пояс для недель, дайджестов и статуса пары |
| `LOG_LEVEL` | `INFO` | Уровень логирования |
| `LOG_FILE` | `logs/bot.log` | Путь к файлу логов |

---

## 🧪 Локальная разработка и тесты

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest -v
ruff check src tests
```

- **47 тестов** (`test_parser.py`, `test_formatting.py`, `test_week.py`, `test_captcha.py`) покрывают все 4 парсера, репозитории SQLite/SQLAlchemy, календарную логику, PNG/ICS генерацию и уведомления.
- **GitHub Actions CI** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) автоматически запускает `pytest -v` и `ruff check src tests` при каждом push и PR в `rework/v2` и `master`.
