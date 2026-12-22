"""Локальный multilingual E5. Никаких сетевых клиентов и загрузок при поиске."""

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from functools import lru_cache
from time import monotonic

from django.conf import settings
from django.db import connection, transaction

from .models import AssistantSettings, KnowledgeVector

FILES = {
    "model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}
_lock = threading.BoundedSemaphore(8)
_cache_lock = threading.Lock()
_load_lock = threading.Lock()


def installed():
    return all((settings.RAG_MODEL_DIR / name).is_file() for name in FILES)


class Encoder:
    def __init__(self, folder):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name, digest in FILES.items():
            with (folder / name).open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                    raise ValueError("Модель повреждена")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(folder / "model_quantized.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()
        self.cache = OrderedDict()

    def vector(self, text):
        import numpy as np

        tokens = self.tokenizer.encode(text).ids
        if len(tokens) > 512:
            tokens = tokens[:511] + tokens[-1:]
        ids = np.array([tokens], dtype=np.int64)
        output = self.session.run(
            None,
            dict(
                input_ids=ids,
                attention_mask=np.ones_like(ids),
                token_type_ids=np.zeros_like(ids),
            ),
        )[0]
        mean = output[0].mean(axis=0)
        return mean / max(float(np.linalg.norm(mean)), 1e-9)

    def passage(self, org, text):
        key = (str(org), hashlib.sha256(text.encode()).digest())
        with _cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        result = self.vector("passage: " + text)
        with _cache_lock:
            self.cache[key] = result
            if len(self.cache) > 8192:
                self.cache.popitem(last=False)
        return result


@lru_cache(maxsize=1)
def encoder(folder):
    try:
        return Encoder(folder)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Локальный поиск недоступен (%s)", type(exc).__name__
        )
        return None


def load():
    with _load_lock:
        return encoder(settings.RAG_MODEL_DIR)


def documents(rows):
    for row in rows:
        text = row["title"] + "\n" + row["text"]
        digest = hashlib.sha256(
            ("e5-v1" + "".join(FILES.values()) + text).encode()
        ).hexdigest()
        yield digest, text


def publish(org, version):
    cfg = AssistantSettings.objects.filter(pk=org, version=version).first()
    if not cfg:
        return
    enabled = cfg.features.get("semantic") and cfg.features.get("knowledge")
    items = dict(documents(cfg.knowledge)) if enabled else {}
    stored = KnowledgeVector.objects.filter(organization_id=org)
    missing = items.keys() - set(stored.values_list("digest", flat=True))
    new = []
    if missing and installed():
        with _lock:
            model = load()
            if model:
                new = [
                    KnowledgeVector(
                        organization_id=org,
                        digest=d,
                        embedding=json.dumps(model.passage(org, items[d]).tolist()),
                    )
                    for d in missing
                ]
    with transaction.atomic():
        if (
            AssistantSettings.objects.select_for_update()
            .filter(pk=org, version=version)
            .exists()
        ):
            stored.exclude(digest__in=items).delete()
            KnowledgeVector.objects.bulk_create(new, ignore_conflicts=True)


def persisted(org, keys, q):
    from uuid import UUID

    import numpy as np

    try:
        org = UUID(str(org))
    except ValueError:
        return {}
    stored = KnowledgeVector.objects.filter(organization_id=org, digest__in=keys)
    if connection.vendor == "postgresql" and settings.RAG_PGVECTOR:
        from django.db.models import FloatField
        from django.db.models.expressions import RawSQL

        score = RawSQL(
            "1 - (embedding::vector <=> %s::vector)",
            [json.dumps(q.tolist())],
            output_field=FloatField(),
        )
        return dict(stored.annotate(score=score).values_list("digest", "score"))
    return {
        d: float(q @ np.asarray(json.loads(v), dtype=np.float32))
        for d, v in stored.values_list("digest", "embedding")
    }


def similarities(org, query, rows):
    if not rows or not query.strip() or not installed() or not _lock.acquire(timeout=5):
        return None
    try:
        model = load()
        if model is None:
            return None
        q = model.vector("query: " + query[:1600])
        deadline = monotonic() + 5
        scores = []
        docs = list(documents(rows))
        known = persisted(org, [d for d, _ in docs], q)
        for digest, text in docs:
            if monotonic() > deadline:
                return None
            scores.append(
                known[digest]
                if digest in known
                else float(q @ model.passage(org, text))
            )
        return scores
    except Exception as exc:
        logging.getLogger(__name__).warning("Ошибка поиска (%s)", type(exc).__name__)
        return None
    finally:
        _lock.release()
