# Рекомендательная система для Яндекс Музыки

Проект выполнен **локально** (Windows 11, Python 3.12), без виртуальной машины. Данные и рекомендации сохраняются в персональный S3-бакет (Yandex Object Storage) и в локальную копию `data/recsys/`.

## Подготовка окружения

```bash
git clone <url этого репозитория>
cd reco-1
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: . .venv/bin/activate
pip install -r requirements.txt
```

### Ключи S3

Скопируйте `.env.example` в `.env` и заполните значения (файл `.env` в git не попадает):

```
S3_ENDPOINT_URL=https://storage.yandexcloud.net
S3_REGION=ru-central1
S3_BUCKET_NAME=<бакет>
AWS_ACCESS_KEY_ID=<ключ>
AWS_SECRET_ACCESS_KEY=<секрет>
```

### Данные

Скачайте три файла в `data/raw/`:
- [tracks.parquet](https://storage.yandexcloud.net/mle-data/ym/tracks.parquet)
- [catalog_names.parquet](https://storage.yandexcloud.net/mle-data/ym/catalog_names.parquet)
- [interactions.parquet](https://storage.yandexcloud.net/mle-data/ym/interactions.parquet)

### Jupyter Lab

```bash
jupyter lab
```

## Расчёт рекомендаций

Код первой части лежит в `recommendations.ipynb` (выполняется сверху вниз, ~45 минут на 16 ядрах, пик памяти ~15 ГБ). Вспомогательные модули:
- `src/config.py`: пути, дата разбиения (16.12.2022), размеры выдач, `random_state`;
- `src/storage.py`: функции `save_parquet` / `load_parquet` пишут локальную копию в `data/<key>` и загружают файл в `s3://<bucket>/<key>`;
- `src/metrics.py`: precision@K, recall@K, coverage, novelty.

Результаты в бакете:

| путь | содержимое |
|---|---|
| `recsys/data/items.parquet` | 1 млн треков: id альбомов, исполнителей, жанров и их названия |
| `recsys/data/events.parquet` | 222,6 млн прослушиваний |
| `recsys/recommendations/top_popular.parquet` | топ-100 популярных за последние 4 недели train |
| `recsys/recommendations/personal_als.parquet` | ALS: 50 треков для каждого из 1,34 млн пользователей |
| `recsys/recommendations/similar.parquet` | ALS i2i: 10 похожих для каждого трека |
| `recsys/recommendations/recommendations.parquet` | итоговые: кандидаты ALS, переранжированные CatBoost |

Метрики и выводы находятся в последнем разделе ноутбука.

# Сервис рекомендаций

Код сервиса рекомендаций находится в файле `recommendations_service.py` (часть 2 проекта).

<*укажите здесь необходимые шаги для запуска сервиса рекомендаций*>

# Инструкции для тестирования сервиса

Код для тестирования сервиса находится в файле `test_service.py` (часть 2 проекта).

<*укажите здесь необходимые шаги для тестирования сервиса рекомендаций*>
