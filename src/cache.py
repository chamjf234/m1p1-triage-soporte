"""Caché de respuestas con hash MD5: el extra credit de la consigna (fase 8, D1 a D3).

Si llega el mismo ticket, con el mismo prompt y para el mismo modelo, la CLI devuelve la
respuesta guardada sin pagar otra llamada. La clave es el MD5 de esas tres cosas: cambiar el
prompt o el modelo deja las respuestas viejas sin efecto solo, sin borrar nada.

MD5 acá identifica un texto; no protege nada. Que la clave sea un hash no oculta la respuesta
guardada, que va en claro: por eso el archivo está en .gitignore (el repo es público).

Lo usa solo la CLI (src/main.py). triage() recibe la caché como parámetro y, sin ella, no la
usa: el runner de evals y el set adversarial miden el modelo, y no le pasan ninguna (D2).

La caché es una optimización: nunca hace fallar la CLI. Un archivo corrupto cuenta como vacío y
una escritura que falla solo deja un aviso, como pasa con metrics.jsonl.
"""
import contextlib
import hashlib
import json
import logging
import os
from pathlib import Path

from pydantic import ValidationError

from src.metrics import prompt_hash
from src.schemas import TriageResponse

log = logging.getLogger(__name__)

# Calculada desde este archivo, como la de metrics.jsonl: funciona desde cualquier carpeta. La
# variable CACHE_PATH la cambia: las specs usan un archivo temporal y no tocan el real.
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "cache.json"


def key(ticket: str, prompt: dict, model: str) -> str:
    """La clave de un ticket: el MD5 del ticket, la huella del prompt y el modelo.

    triage() le pasa el ticket ya redactado, así que la clave nunca se calcula sobre una tarjeta
    o una clave en claro. Solo se recortan los espacios de los bordes: otro texto es otro ticket.
    """
    # Una lista en JSON: las tres partes quedan delimitadas sin tener que elegir un separador.
    # Con el ensure_ascii por defecto (como en prompt_hash), un surrogate suelto en el ticket no
    # rompe: se escapa. Con ensure_ascii=False, el .encode("utf-8") de abajo levantaría
    # UnicodeEncodeError y tiraría la CLI por una optimización.
    raw = json.dumps([ticket.strip(), prompt_hash(prompt), model])
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


class Cache:
    """Las respuestas guardadas, en un JSON de clave a respuesta.

    ponytail: sin tamaño máximo, sin vencimiento y sin lock. Techos medidos: con escrituras en
    paralelo se pierden entradas (8 procesos x 20 escrituras dejaron 9 de 160), y con unas 10 000
    entradas (4 MB) cada consulta lee el archivo entero, unos 50 ms. Para una CLI que usa un
    agente alcanza; si fuera un servicio, pasar a sqlite3 o sumar un lock y un límite (LRU).
    """

    def __init__(self, path: Path | None = None):
        self.path = Path(path or os.getenv("CACHE_PATH") or DEFAULT_PATH)

    def _load(self) -> dict:
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}  # la primera vez no hay archivo: no es un error
        except (OSError, ValueError) as error:  # ValueError incluye el JSON roto y el UTF-8 roto
            log.warning("caché ilegible en %s, la ignoro: %s", self.path, error)
            return {}
        return entries if isinstance(entries, dict) else {}

    def get(self, cache_key: str) -> TriageResponse | None:
        """La respuesta guardada, o None. Una que ya no cumple el contrato cuenta como ausente."""
        stored = self._load().get(cache_key)
        if stored is None:
            return None
        try:
            return TriageResponse.model_validate(stored)
        except ValidationError:
            return None  # el schema cambió desde que se guardó: se vuelve a pedir

    def put(self, cache_key: str, response: TriageResponse) -> None:
        entries = self._load()
        entries[cache_key] = response.model_dump()
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Se escribe en un archivo aparte y después se reemplaza: si el proceso se corta a
            # mitad de la escritura, el cache.json anterior queda entero.
            tmp.write_bytes(json.dumps(entries, ensure_ascii=False).encode("utf-8"))
            os.replace(tmp, self.path)
        except OSError as error:
            # Si falló el reemplazo, no deja el .tmp suelto. suppress: borrar también puede fallar
            # (la carpeta padre es un archivo) y eso no debe tapar el aviso ni tirar la CLI.
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            # La respuesta ya está pagada y se devuelve igual: mejor perder la caché que la respuesta.
            log.warning("no se pudo guardar en la caché %s: %s", self.path, error)
