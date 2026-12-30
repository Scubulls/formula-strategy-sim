"""Why a model could not answer, as one plain sentence in both languages.

The service's own message is never passed on: it can repeat parts of the API key.
"""

from __future__ import annotations

import httpx

_SENTENCES = {
    "key": (
        "AI servisi anahtarı kabul etmedi. Ayarlar'dan anahtarı ve yetkilerini kontrol et.",
        "The AI service did not accept the key. Check the key and its permissions in Settings.",
    ),
    "credit": (
        "AI servisindeki bakiye veya kota bitmiş. Servisin kendi sitesinden kontrol et.",
        "The credit or quota at the AI service is used up. Check it on the service's own site.",
    ),
    "busy": (
        "AI servisi şu an çok fazla istek aldığını söylüyor. Biraz bekleyip yeniden dene.",
        "The AI service says it is getting too many requests. Wait a little and try again.",
    ),
    "missing": (
        "Model veya adres bulunamadı. Ayarlar'dan model adını ve sunucu adresini kontrol et.",
        "The model or address was not found. Check the model name and server address in Settings.",
    ),
    "refused": (
        "Sunucu isteği kabul etmedi. Bu model sohbet için uygun olmayabilir; başka bir model dene.",
        "The server did not accept the request. This model may not be made for chat; try another one.",
    ),
    "down": (
        "AI sunucusunda bir sorun var. Daha sonra yeniden dene.",
        "The AI server has a problem. Try again later.",
    ),
    "slow": (
        "AI sunucusu zamanında cevap vermedi.",
        "The AI server did not answer in time.",
    ),
    "unreachable": (
        "AI sunucusuna ulaşılamadı. Adresi kontrol et; yerel bir sunucuysa çalıştığından emin ol.",
        "The AI server could not be reached. Check the address; if it is a local server, make sure it is running.",
    ),
    "https": (
        "Anahtar açıkta gitmesin diye bulut servisinin adresi https:// ile başlamalı.",
        "The address of a cloud service must start with https://, so that the key is not sent in the open.",
    ),
    "other": (
        "Model cevap veremedi.",
        "The model could not answer.",
    ),
}


def sentences(code: str) -> tuple[str, str]:
    """The Turkish and the English sentence for a code."""
    return _SENTENCES[code]


def problem_code(exc: Exception) -> str:
    """Sort an error into one of the codes above."""
    if isinstance(exc, httpx.TimeoutException):
        return "slow"
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        body = exc.response.text.lower()
        if status == 402 or "insufficient_quota" in body or "credit balance" in body:
            return "credit"
        if status in (401, 403) or (status == 400 and "api key" in body):
            return "key"
        if status == 404:
            return "missing"
        if status == 429:
            return "busy"
        return "down" if status >= 500 else "refused"
    if isinstance(exc, (httpx.TransportError, httpx.InvalidURL)):
        return "unreachable"
    return "other"
