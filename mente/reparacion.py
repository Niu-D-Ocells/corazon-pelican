"""Reparación determinista de los campos opcionales de una respuesta (CP-421).

Un apunte de más en el cuaderno o un paso de obra que hoy no toca no deben tirar el pensamiento entero.
Solo se tocan campos sin efectos sociales: `actos`, `intencion`, `dialogo` y `memoria` siguen siendo
todo o nada (ADR-0003).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

SEMILLAS_POR_DIA = 2
"""Cupo de `GestorCuaderno.MaxSemillasPorDia` en el motor."""

FORMATOS_CUADRO = frozenset({"boceto", "cuadro_pequeno", "cuadro_mediano"})

CAMPOS_PRESCINDIBLES = frozenset({"obra", "semillas", "agenda", "talla", "talla_nota", "exposicion"})

_CAMPOS_DECISION = ("titulo", "tema", "composicion", "paleta", "nota")


def pasos_obra_hoy(hechos: dict[str, Any]) -> list[str]:
    """Pasos de obra ofrecidos hoy. `abandonar` a solas equivale a que la obra espere (motores < 0.3.3)."""
    acciones = [a for a in hechos.get("acciones_obra") or [] if isinstance(a, str)]
    return [] if acciones == ["abandonar"] else acciones


def cupo_semillas(pulso: dict[str, Any]) -> int:
    """Semillas que aún caben hoy, contadas igual que el motor: por el día de las ya anotadas."""
    dia = (pulso.get("tiempo_juego") or {}).get("dia")
    cuaderno = (pulso.get("hechos") or {}).get("cuaderno") or []
    de_hoy = sum(1 for s in cuaderno if isinstance(s, dict) and dia is not None and s.get("dia") == dia)
    return max(0, SEMILLAS_POR_DIA - de_hoy)


def _reparar_agenda(agenda: Any) -> Any:
    if not isinstance(agenda, dict) or not agenda:
        return agenda
    if "hito" in agenda:
        return [agenda]
    entradas = []
    for hito, valor in agenda.items():
        if isinstance(valor, str):
            entradas.append({"hito": hito, "estado": valor})
        elif isinstance(valor, dict):
            entradas.append({"hito": hito, **valor})
        else:
            return agenda
    return entradas


def _reparar_semillas(semillas: Any, cupo: int) -> Any:
    if not isinstance(semillas, list):
        return semillas
    textos = [s["texto"] if isinstance(s, dict) and isinstance(s.get("texto"), str) else s for s in semillas]
    return textos[:cupo]


def _completar_obra(obra: dict[str, Any], taller: dict[str, Any]) -> dict[str, Any]:
    """Rellena lo que el motor ya sabe de la obra en curso: id, formato, decisión y parte pendiente."""
    accion = obra.get("accion")
    if accion == "abrir" or not taller.get("id"):
        return obra
    completa = dict(obra)
    completa.setdefault("obra_id", taller["id"])
    if taller.get("formato"):
        completa.setdefault("formato", taller["formato"])

    guardada = taller.get("decision")
    if isinstance(guardada, dict):
        propuesta = completa.get("decision")
        propuesta = propuesta if isinstance(propuesta, dict) else {}
        completa["decision"] = {
            **propuesta,
            **{c: propuesta.get(c) or guardada[c] for c in _CAMPOS_DECISION if propuesta.get(c) or guardada.get(c)},
        }

    if accion == "trabajar":
        if not completa.get("parte"):
            pendiente = next(
                (p.get("id") for p in taller.get("plan") or [] if isinstance(p, dict) and p.get("estado") == "pendiente"),
                None,
            )
            if pendiente:
                completa["parte"] = pendiente
        if completa.get("formato") in FORMATOS_CUADRO and completa.get("texto"):
            # En un cuadro no hay texto literario: lo escrito ahí es lo que se estudia hoy.
            texto = completa.pop("texto")
            completa.setdefault("instruccion_visual", texto)
    return completa


def reparar_respuesta(
    pulso: dict[str, Any],
    respuesta: dict[str, Any],
    esquema: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Normaliza los campos opcionales. Devuelve `(respuesta, omitidos)` sin modificar la original."""
    reparada = dict(respuesta)
    props = esquema.get("properties") or {}
    taller = (pulso.get("hechos") or {}).get("obra_en_taller")

    if "agenda" in reparada:
        reparada["agenda"] = _reparar_agenda(reparada["agenda"])
    if "semillas" in reparada:
        reparada["semillas"] = _reparar_semillas(reparada["semillas"], cupo_semillas(pulso))
    if isinstance(reparada.get("obra"), dict) and isinstance(taller, dict):
        reparada["obra"] = _completar_obra(reparada["obra"], taller)

    omitidos = [
        campo
        for campo in sorted(CAMPOS_PRESCINDIBLES & reparada.keys())
        if campo not in props
        or (campo == "semillas" and reparada[campo] == [])
        or (campo == "talla_nota" and not reparada.get("talla"))
    ]
    for campo in omitidos:
        reparada.pop(campo)
    return reparada, omitidos


def omitir_prescindibles(
    respuesta: dict[str, Any], errores: list[str]
) -> tuple[dict[str, Any], list[str]] | None:
    """Quita los campos prescindibles con errores, o `None` si falla algo que no lo es."""
    campos = {e.split(":", 1)[0].split("/", 1)[0] for e in errores}
    if not campos or not campos <= CAMPOS_PRESCINDIBLES:
        return None
    if "talla" in campos and "talla_nota" in respuesta:
        campos.add("talla_nota")
    return {k: v for k, v in respuesta.items() if k not in campos}, sorted(campos)


def reparar_y_validar(
    pulso: dict[str, Any],
    respuesta: dict[str, Any],
    esquema: dict[str, Any],
    validar: Callable[[dict[str, Any], Any, dict[str, Any]], list[str]],
    *,
    ultimo_intento: bool,
) -> tuple[dict[str, Any], list[str], dict[str, Any] | None]:
    """Repara, valida y, agotados los reintentos, renuncia a los campos prescindibles que sigan fallando.

    Devuelve `(respuesta, errores, evento)`; `evento` describe para la telemetría lo que se omitió.
    """
    candidata, omitidos = reparar_respuesta(pulso, respuesta, esquema)
    errores = validar(pulso, candidata, esquema)
    causas: list[str] = []
    if errores and ultimo_intento and (reducida := omitir_prescindibles(candidata, errores)) is not None:
        restantes = validar(pulso, reducida[0], esquema)
        if not restantes:
            candidata, causas, errores = reducida[0], errores, []
            omitidos = sorted({*omitidos, *reducida[1]})
    if not omitidos or errores:
        return candidata, errores, None
    return candidata, errores, {
        "tipo": "campo_omitido",
        "pulso_id": pulso.get("id"),
        "epoca": pulso.get("epoca"),
        "motivo_pulso": pulso.get("motivo"),
        "campos": omitidos,
        "errores": causas,
    }
