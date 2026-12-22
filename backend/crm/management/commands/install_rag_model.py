"""Явная установка по закреплённой ревизии, вне пути обработки сообщений."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from crm.assistant.semantic import FILES

BASE = "https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/"


class Command(BaseCommand):
    help = "Загрузить локальную модель E5 и проверить контрольные суммы"

    def handle(self, *args, **options):
        directory = settings.RAG_MODEL_DIR
        directory.mkdir(exist_ok=True, parents=True)
        for name, expected in FILES.items():
            dest = directory / name
            if dest.is_file():
                with dest.open("rb") as fp:
                    if hashlib.file_digest(fp, "sha256").hexdigest() == expected:
                        self.stdout.write(f"{name} уже установлен")
                        continue
            url = BASE + ("onnx/" if name.endswith(".onnx") else "") + name
            with NamedTemporaryFile(dir=directory, delete=False) as tmp:
                path = Path(tmp.name)
                try:
                    sha = hashlib.sha256()
                    with urlopen(url, timeout=60) as response:
                        while block := response.read(1024**2):
                            if tmp.tell() + len(block) > 150 * 1024**2:
                                raise CommandError("Превышен размер файла модели.")
                            sha.update(block)
                            tmp.write(block)
                    if sha.hexdigest() != expected:
                        raise CommandError("Контрольная сумма модели не совпала.")
                    tmp.close()
                    path.replace(dest)
                finally:
                    path.unlink(missing_ok=True)
            self.stdout.write(f"Установлен {name}")
