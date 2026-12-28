# AT_ONTOLOGY_UNION

Сервис объединения онтологий для построения обобщённой онтологии
направления/специальности подготовки.

## Возможности

- Настройки по модели онтологии: типы вершин и связей, необязательный тип
  иерархической связи.
- Предпросмотр результата объединения 2+ совместимых онтологий без записи в БД
  (`POST /api/preview/`).
- Выбор свойств для сопоставления при запуске (`property_selection`) —
  значения выбранных свойств учитываются в Similarity Flooding через
  `profile_text`.
- Два режима: с иерархией (дерево + контекст родителя/детей) и без иерархии
  (плоские таблицы, σ⁰ по label/profile).
- Сохранение результата как отдельной онтологии `AT-ONTOLOGY` (публичной или
  личной) в одной транзакции (`POST /api/save/`).
- Статистика выбранных онтологий (`POST /api/selection-stats/`) с разбивкой
  по типам вершин/связей и онтологиям; лимиты операций — 600 вершин и 2000
  связей суммарно (превышение блокирует `preview`/`save` и кнопку расчёта).
- Аутентификация через `AT_USER_NG` (`AuthWorker`), компонент `at_queue`
  `ATOntologyUnion`.

## Требования

- Python 3.12, Poetry.
- RabbitMQ и запущенный `at_queue` (для полноценного запуска).
- `AT_USER_NG` (`AuthWorker`) для авторизации.
- Общая онтологическая БД `AT-ONTOLOGY` (SQLite локально, PostgreSQL в
  production); служебная БД `default` для настроек моделей.

## Переменные окружения

Полный список и безопасные значения — в `.env.sample`:

- `DB_*` — служебная БД Django (`default`), по умолчанию
  `at_ontology_union.sqlite3`;
- `ONTOLOGY_DB_*` — общая онтологическая БД (`ontology`);
- `AT_ONTOLOGY_UNION_HOST`, `AT_ONTOLOGY_UNION_PORT` — адрес сервера
  (CLI: `--server-host`, `--server-port`);
- `RABBITMQ_*` — подключение к RabbitMQ / `at_queue`;
- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CORS_*`;
- `DJANGO_SUPERUSER_*` — суперпользователь Django при старте.

Приоритет: CLI > переменные окружения > `.env` > значения по умолчанию.

## Запуск и проверка

```bash
poetry install
cp .env.sample .env
poetry run python -m at_ontology_union
poetry run python -m at_ontology_union call_command <command> [args]   # Django management-команда без запуска сервера
```

Проверка:

```bash
poetry run python manage.py check
poetry run python manage.py test at_ontology_union.apps.union.tests
```

> Зависимость `at-ontology-similarity` подключается как git-пакет; до
> публикации репозитория пакета в локальной разработке допустима временная
> editable-установка `pip install --no-deps -e ../AT_ONTOLOGY_SIMILARITY`.
