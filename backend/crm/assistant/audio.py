"""Платный звук нормализуем и ограничиваем по фактическому числу PCM-сэмплов."""

import io
import subprocess
import wave

from imageio_ffmpeg import get_ffmpeg_exe

from crm.core.errors import ApiError

from .billing import ceildiv


def normalize(content):
    try:
        pcm = subprocess.run(
            [
                get_ffmpeg_exe(),
                "-threads",
                "1",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-protocol_whitelist",
                "pipe",
                "-i",
                "pipe:0",
                "-vn",
                "-t",
                "1501",
                "-ac",
                "1",
                "-ar",
                "8000",
                "-f",
                "s16le",
                "pipe:1",
            ],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=True,
        ).stdout
    except (FileNotFoundError, RuntimeError):
        raise ApiError("Сервер не настроен для безопасной проверки аудио.", 503)
    except (OSError, subprocess.SubprocessError):
        raise ApiError("Не удалось проверить длительность записи.")
    seconds = ceildiv(len(pcm), 16000)
    if not 0 < seconds <= 1500:
        raise ApiError("Запись должна длиться до 25 минут.")
    out = io.BytesIO()
    # Поток PCM в WAV ограничен размером загрузки провайдера.
    if len(pcm) > 24_000_000:
        raise ApiError("Разделите запись на части до 25 минут.")
    with wave.open(out, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", ""))
        wav.writeframes(pcm)
    return out.getvalue(), seconds
