# -*- coding: utf-8 -*-
"""SCN - nothing to install in this edition: the reader is always off."""
import contextlib

LEVELS = ('off',)
ALIASES = {}
MODELS = {}
RANK = {}
OCR_ONLY = ()
VERSION = 0
FRONT_VERSION = 0
STATE = {'level': 'off', 'phase': 'off', 'detail': '', 'progress': None, 'model': '', 'read': 0, 'error': ''}
_INST = [0.0, {}]
BUSY = lambda: False


def status():
    return dict(STATE, levels={}, ready=False, awake=False, quant='', installed={}, langs={})


def ready(): return False
def enable(level, logf=None): STATE['level'] = 'off'
def wake(): pass
def stop(): pass
def classify_side(*a, **k): return None
def read(*a, **k): return None
def describe_front(*a, **k): return None
def _model_cached(*a, **k): return False


@contextlib.contextmanager
def heavy():
    yield
