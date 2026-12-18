"""Константы проекта: пути, даты разбиения, размеры выдач."""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = ROOT / "data"          # локальная копия; ключи S3 = пути внутри этой папки
RAW_DIR = DATA_ROOT / "raw"        # исходные parquet из задания

RANDOM_STATE = 42

# Разбиение: train = [.., TRAIN_END), test = [TRAIN_END, ..)
TRAIN_END = pd.Timestamp("2022-12-16")
# Внутри test: test_labels = [TRAIN_END, LABELS_END) — таргет ранкера,
#              test_eval   = [LABELS_END, ..)       — итоговая оценка
LABELS_END = pd.Timestamp("2022-12-23")

TOP_POP_WEEKS = 4
TOP_POP_N = 100

ALS_FACTORS = 64
ALS_ITERS = 15
ALS_REG = 0.05

N_ALS = 50        # кандидатов ALS на пользователя
N_SIMILAR = 10    # похожих на трек
N_FINAL = 50      # итоговых рекомендаций на пользователя
K_EVAL = 10       # K для метрик
NEG_PER_POS = 4   # негативов на позитив при обучении ранкера

KEY_DATA = "recsys/data/"
KEY_RECS = "recsys/recommendations/"
