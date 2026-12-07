"""Carga de prompts versionados desde prompts/<version>.yaml (M1L2).

Los prompts viven en YAML, fuera del código, por dos razones:
- Se pueden comparar versiones (v1, v2...) con el runner de evals sin tocar Python.
- Cada versión documenta su técnica y sus notas al lado del texto: el "por qué" queda
  versionado junto con el "qué".
"""
from pathlib import Path

import yaml

# Ruta absoluta a la carpeta prompts/, calculada desde ESTE archivo y no desde la
# carpeta donde se ejecuta el comando. Así funciona igual si se corre la CLI desde
# M1P1/, desde src/ o desde el runner de evals.
#   __file__            -> .../M1P1/src/prompts.py
#   .resolve().parent   -> .../M1P1/src
#   .parent             -> .../M1P1
PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def available_versions() -> list[str]:
    """Versiones de prompt disponibles: los nombres de prompts/*.yaml, sin extensión."""
    return sorted(p.stem for p in PROMPTS_DIR.glob("*.yaml"))


def load_prompt(version: str) -> dict:
    """Lee prompts/<version>.yaml y devuelve su contenido como dict.

    Claves que usamos: "system" (instrucciones fijas) y "user" (plantilla con {ticket}).
    """
    path = PROMPTS_DIR / f"{version}.yaml"

    # Fallamos temprano y con un mensaje útil: listar las versiones que SÍ existen
    # ahorra ir a buscarlas a mano cuando alguien escribe --prompt v3 por error.
    if not path.exists():
        raise FileNotFoundError(f"No existe el prompt '{version}'. Disponibles: {available_versions()}")

    # safe_load y no load: yaml.load puede construir objetos Python arbitrarios desde
    # el archivo (un riesgo de seguridad). safe_load solo crea tipos básicos.
    # encoding="utf-8" explícito porque en Windows el default es cp1252 y rompe las tildes.
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def build_messages(prompt: dict, ticket: str) -> list[dict]:
    """Arma la lista de mensajes con el formato de chat (rol + contenido).

    Solo la parte "user" pasa por .format(): el ticket se inserta como VALOR, así que
    aunque el cliente escriba llaves { } en su mensaje, no rompen la plantilla.
    """
    return [
        {"role": "system", "content": prompt["system"]},
        {"role": "user", "content": prompt["user"].format(ticket=ticket)},
    ]
