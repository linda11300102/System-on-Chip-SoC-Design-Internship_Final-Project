"""v3.7.29: the acceptance rule is "every photo >= 95%" (own confidence in 重新診斷). On the user's 1605
photos the trainer's l2 1e-3 and brightness copies gave 79-96% of a class's photos >= 0.95; l2 1e-5
(model.TRAIN_L2), no copies (model.TRAIN_AUG False) and 2000 epochs give 95.1-98.7% with 判對率
98.3-100% (was 98.0-100%). 重新診斷 now trains exactly like the trainer (model.train_momentum,
datacheck.ITERS = 2000) so its numbers are the trained model's.
    EGO_FAKE=1 python3 -m pytest -q tests/test_v3729.py
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ego import datacheck, model  # noqa: E402


def test_settings():
    assert model.TRAIN_L2 == 1e-5 and model.TRAIN_AUG is False
    assert datacheck.ITERS == 2000
    assert model.TrainJob(["photo"], ["紅參", "黨參"], 10).l2 == model.TRAIN_L2


def test_train_momentum_is_the_trainers_step():
    """same update as TrainJob: two separable classes end up near-certain"""
    rng = np.random.default_rng(0)
    A = np.concatenate([rng.normal(-2, 1, (50, 4)), rng.normal(2, 1, (50, 4))]).astype(np.float32)
    y = np.array([0] * 50 + [1] * 50)
    W, b = model.train_momentum(A, y, 2, 300)
    p = model.softmax(A @ W + b)
    assert (p.argmax(1) == y).mean() == 1.0 and np.median(p[np.arange(100), y]) > 0.99


def test_less_l2_is_more_sure_on_the_same_data():
    rng = np.random.default_rng(1)
    A = np.concatenate([rng.normal(-0.5, 1, (80, 6)), rng.normal(0.5, 1, (80, 6))]).astype(np.float32)
    y = np.array([0] * 80 + [1] * 80)
    sure = []
    for l2 in (1e-3, 1e-5):
        W, b = model.train_momentum(A, y, 2, 2000, l2=l2)
        p = model.softmax(A @ W + b)
        sure.append(float(np.mean(p[np.arange(160), y] >= 0.95)))
    assert sure[1] >= sure[0], sure
