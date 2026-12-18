"""Чтение и запись parquet напрямую в S3 (Yandex Object Storage).

Ключ это путь объекта в бакете, например "recsys/data/items.parquet".
Файлы на диск не пишутся: pyarrow пишет и читает прямо в бакете, при
чтении скачиваются только запрошенные колонки. Ключи доступа берутся
из окружения или из .env (см. .env.example).
"""
from __future__ import annotations

import os
from functools import lru_cache

import pandas as pd
import pyarrow.parquet as pq
from dotenv import load_dotenv
from pyarrow import fs

from src.config import ROOT

load_dotenv(ROOT / ".env")


@lru_cache(maxsize=1)
def _s3() -> fs.S3FileSystem:
    scheme, _, host = os.environ["S3_ENDPOINT_URL"].partition("://")
    return fs.S3FileSystem(
        access_key=os.environ["AWS_ACCESS_KEY_ID"],
        secret_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        endpoint_override=host,
        scheme=scheme,
        region=os.environ.get("S3_REGION", "ru-central1"),
    )


def _bucket() -> str:
    return os.environ["S3_BUCKET_NAME"]


def _path(key: str) -> str:
    return f"{_bucket()}/{key}"


def save_parquet(df: pd.DataFrame, key: str) -> None:
    """Записывает df в s3://<bucket>/<key> (сжатие zstd)."""
    df.to_parquet(_path(key), filesystem=_s3(), index=False, compression="zstd")


def load_parquet(key: str, **kwargs) -> pd.DataFrame:
    """Читает s3://<bucket>/<key>; kwargs как у pd.read_parquet (columns=...)."""
    return pd.read_parquet(_path(key), filesystem=_s3(), **kwargs)


def parquet_rows(key: str) -> int:
    """Число строк по метаданным файла, без скачивания данных."""
    with _s3().open_input_file(_path(key)) as f:
        return pq.ParquetFile(f).metadata.num_rows


def delete(key: str) -> None:
    """Удаляет объект из бакета."""
    _s3().delete_file(_path(key))


def list_s3(prefix: str = "recsys/") -> pd.DataFrame:
    """Объекты, чей ключ начинается с prefix: ключ, размер в МБ, время изменения.

    Как префикс в S3: подходит и папка ("recsys/"), и полный ключ файла.
    """
    parent = prefix.rsplit("/", 1)[0] if "/" in prefix else ""
    selector = fs.FileSelector(_path(parent).rstrip("/"), recursive=True,
                               allow_not_found=True)
    rows = []
    for info in _s3().get_file_info(selector):
        key = info.path.split("/", 1)[1]
        if info.type == fs.FileType.File and key.startswith(prefix):
            rows.append({"key": key,
                         "size_mb": round(info.size / 1024**2, 2),
                         "last_modified": info.mtime})
    return pd.DataFrame(rows, columns=["key", "size_mb", "last_modified"])
