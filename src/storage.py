"""Сохранение и загрузка parquet: локальная копия в data/<key> + S3 (Yandex Object Storage).

Ключ — путь вида "recsys/data/items.parquet": он же ключ объекта в бакете
и путь внутри локальной папки data/. Креды берутся из .env (см. .env.example).
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
from boto3.s3.transfer import TransferConfig
from dotenv import load_dotenv

from src.config import DATA_ROOT, ROOT

load_dotenv(ROOT / ".env")

_TRANSFER = TransferConfig(multipart_threshold=64 * 1024**2, multipart_chunksize=64 * 1024**2)


@lru_cache(maxsize=1)
def _client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        region_name=os.environ.get("S3_REGION", "ru-central1"),
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    )


def _bucket() -> str:
    return os.environ["S3_BUCKET_NAME"]


def local_path(key: str) -> Path:
    return DATA_ROOT / key


def upload(key: str) -> None:
    """Загрузить локальный файл data/<key> в s3://<bucket>/<key>."""
    _client().upload_file(str(local_path(key)), _bucket(), key, Config=_TRANSFER)


def download(key: str) -> Path:
    path = local_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    _client().download_file(_bucket(), key, str(path), Config=_TRANSFER)
    return path


def save_parquet(df: pd.DataFrame, key: str, to_s3: bool = True) -> Path:
    """Записать df в data/<key> и (по умолчанию) загрузить в бакет."""
    path = local_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False, compression="zstd")
    if to_s3:
        upload(key)
    return path


def load_parquet(key: str, **kwargs) -> pd.DataFrame:
    """Прочитать локальную копию; если её нет — скачать из бакета."""
    path = local_path(key)
    if not path.exists():
        download(key)
    return pd.read_parquet(path, **kwargs)


def list_s3(prefix: str = "recsys/") -> pd.DataFrame:
    """Список объектов в бакете под prefix (ключ, размер в МБ, время изменения)."""
    rows = []
    for page in _client().get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=prefix):
        for obj in page.get("Contents", []):
            rows.append({"key": obj["Key"], "size_mb": round(obj["Size"] / 1024**2, 2),
                         "last_modified": obj["LastModified"]})
    return pd.DataFrame(rows, columns=["key", "size_mb", "last_modified"])
