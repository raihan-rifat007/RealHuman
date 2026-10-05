"""ZSTD compression for message content before database storage.

Uses Zstandard compression to reduce database storage usage.

Поддерживаемые бэкенды (в порядке приоритета):
  1. внешняя библиотека `zstandard` (Python < 3.14);
  2. встроенный модуль `compression.zstd` (Python >= 3.14).

Если ни один бэкенд не доступен — сжатие отключается, данные пишутся как есть
(graceful degradation, без падения приложения).
"""

from __future__ import annotations

                                                                         
                                                                                 
MIN_COMPRESS_BYTES = 256

                                                                          
MIN_COMPRESSION_RATIO = 0.9


def _load_zstandard():
    """Attempts to load the external zstandard library."""
    try:
        import zstandard                
        return zstandard
    except Exception:
        return None


def _load_builtin_zstd():
    """Attempts to load the built-in compression.zstd module."""
    try:
        from compression import zstd                
        return zstd
    except Exception:
        return None


_zstd_backend = _load_zstandard()
_builtin_zstd = _load_builtin_zstd()


def _available() -> bool:
    return _zstd_backend is not None or _builtin_zstd is not None


def compress_text(text: str) -> bytes | None:
    """Compresses text into bytes when compression provides a meaningful size reduction.
    """
    if not text or not _available():
        return None

    raw = text.encode("utf-8")
    if len(raw) < MIN_COMPRESS_BYTES:
        return None

    try:
        if _zstd_backend is not None:
            cctx = _zstd_backend.ZstdCompressor()
            data = cctx.compress(raw)
        else:
            data = _builtin_zstd.compress(raw)
    except Exception:
        return None

                                                    
    if len(data) >= int(len(raw) * MIN_COMPRESSION_RATIO):
        return None

    return data


def decompress_text(data: bytes) -> str:
    """Decompresses ZSTD data back into a string."""
    if not data:
        return ""

    if _zstd_backend is not None:
        dctx = _zstd_backend.ZstdDecompressor()
        return dctx.decompress(data).decode("utf-8", errors="replace")

    return _builtin_zstd.decompress(data).decode("utf-8", errors="replace")


def decompress_content(content: str, content_compressed: bytes | None, compressed: bool) -> str:
    """Returns readable message content, decompressing compressed content when necessary.
    """
    if compressed and content_compressed is not None:
        try:
            return decompress_text(content_compressed)
        except Exception:
                                                                     
            return content
    return content
