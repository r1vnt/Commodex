"""Streaming chunks with at most one in-flight task per worker."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from decimal import localcontext
from itertools import islice

from .validation import positive_size


def iter_chunks(items, size):
    positive_size(size, "chunk_size")
    source = iter(items)
    while chunk := tuple(islice(source, size)):
        yield chunk


def _run(fn, item):
    with localcontext():
        return fn(item)


def ordered_map(fn, items, workers):
    positive_size(workers, "workers")
    if workers == 1:
        for item in items:
            yield _run(fn, item)
        return
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending = deque()
        for item in items:
            pending.append(executor.submit(copy_context().run, _run, fn, item))
            if len(pending) == workers:
                yield pending.popleft().result()
        for future in pending:
            yield future.result()
