"""CP-421: una mente por personaje y respuestas que no se pierden por un campo prescindible."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from mente.cliente_motor import AlmacenCursor, CicloMente, ClienteMotor, RegistroTelemetria
from mente.ensamblador import ensamblar_prompt
from mente.modelos import FakeLLM, estrechar_esquema, validar_respuesta_estrechada
from mente.obras_texto import quitar_encabezados
from mente.reparacion import omitir_prescindibles, reparar_respuesta
from mente.servicio import cargar_config, construir_ciclo
from mente.tests.test_mente import MotorSimulado
from mente.tests.test_obras_texto import _pulso_con_taller
from mente.tests.test_obras_visuales import VOZ_LEAH, _decision_anclada, _pulso_leah_lago

DECISION = {"titulo": "Luz", "tema": "el lago", "composicion": "franja baja", "paleta": "gris", "nota": "sin prisa"}


def _pulso_boceto(acciones: list[str], *, fase: str = "borrador", pulso_id: int = 51) -> dict[str, Any]:
    pulso = _pulso_leah_lago(pulso_id=pulso_id, epoca="ep-421")
    pulso["obras"] = [{"id": "leah-0006", "prosa": "boceto: Luz", "estado": "en_curso"}]
    pulso["hechos"] |= {
        "acciones_obra": acciones,
        "obra_en_taller": {
            "id": "leah-0006",
            "formato": "boceto",
            "titulo": "Luz",
            "decision": DECISION,
            "fase": fase,
            "plan": [
                {"id": "forma", "intencion": "la forma del agua", "estado": "borrador"},
                {"id": "textura", "intencion": "la madera mojada", "estado": "pendiente"},
            ],
            "sesiones": 1,
            "revisiones": 0,
        },
    }
    return pulso


def _ciclo(tmp_path: Path, pulsos: list[dict[str, Any]], respuestas: list[Any], **kw: Any):
    motor = MotorSimulado(epoca=pulsos[0]["epoca"])
    motor.pulsos = pulsos
    modelo = FakeLLM(respuestas)
    ruta = tmp_path / "telemetria.jsonl"
    ciclo = CicloMente(
        ClienteMotor(transport=httpx.MockTransport(motor.handler)),
        modelo,
        VOZ_LEAH,
        almacen_cursor=AlmacenCursor(tmp_path / "cursor.json"),
        telemetria=RegistroTelemetria(ruta),
        **kw,
    )

    def eventos() -> list[dict[str, Any]]:
        return [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines()]

    return ciclo, motor, modelo, eventos


def test_cada_mente_atiende_solo_los_pulsos_de_su_personaje(tmp_path: Path) -> None:
    leah = _pulso_leah_lago(pulso_id=1, epoca="ep-421")
    elliott = {**_pulso_leah_lago(pulso_id=2, epoca="ep-421"), "personaje": "elliott"}
    ciclo, _, modelo, _ = _ciclo(tmp_path, [leah, elliott], [{"pensamiento": "Miro el lago."}], personaje="leah")

    assert [r.pulso_id for r in ciclo.ejecutar_paso()] == [1]
    assert len(modelo.llamadas) == 1
    assert ciclo.cursor.since == 2, "el cursor avanza también por los pulsos ajenos"


@pytest.mark.parametrize(
    ("argv", "env", "esperado"),
    [([], {}, None), ([], {"CORAZON_PERSONAJE": "elliott"}, "elliott"), (["--personaje", "leah"], {}, "leah")],
)
def test_solo_filtra_si_se_nombra_al_personaje(argv: list[str], env: dict[str, str], esperado: str | None) -> None:
    ciclo, cliente = construir_ciclo(cargar_config(argv, env=env), modelo=FakeLLM([]))
    cliente.close()
    assert ciclo.personaje == esperado


@pytest.mark.parametrize("acciones", [[], ["abandonar"]])
def test_tras_la_sesion_del_dia_la_obra_espera_y_el_pensamiento_se_conserva(tmp_path: Path, acciones: list[str]) -> None:
    pulso = _pulso_boceto(acciones)
    assert "obra" not in estrechar_esquema(pulso)["properties"]
    ciclo, motor, modelo, eventos = _ciclo(
        tmp_path,
        [pulso],
        [{"pensamiento": "Quiero seguir con la textura.", "obra": {"accion": "trabajar", "parte": "textura"}}],
    )

    assert ciclo.ejecutar_paso()[0].estado == "aceptada"
    assert len(modelo.llamadas) == 1, "no gasta un reintento que empujaría a abandonar"
    assert "obra" not in motor.respuestas_recibidas[0]
    assert [e["campos"] for e in eventos() if e["tipo"] == "campo_omitido"] == [["obra"]]
    assert "`abandonar`" not in modelo.llamadas[0].prompt.usuario


def test_la_obra_en_curso_completa_lo_que_el_motor_ya_sabe() -> None:
    pulso = _pulso_boceto(["trabajar", "abandonar"])
    esquema = estrechar_esquema(pulso)
    base = {"pensamiento": "Sigo.", "epoca": "ep-421", "basada_en": 51}

    reparada, omitidos = reparar_respuesta(
        pulso, {**base, "obra": {"accion": "trabajar", "texto": "vetas oscuras junto al agua"}}, esquema
    )
    assert omitidos == []
    assert reparada["obra"] == {
        "accion": "trabajar",
        "obra_id": "leah-0006",
        "formato": "boceto",
        "decision": DECISION,
        "parte": "textura",
        "instruccion_visual": "vetas oscuras junto al agua",
    }
    assert validar_respuesta_estrechada(pulso, reparada, esquema) == []

    sin_material, _ = reparar_respuesta(pulso, {**base, "obra": {"accion": "trabajar"}}, esquema)
    assert any("instruccion_visual" in e for e in validar_respuesta_estrechada(pulso, sin_material, esquema))


def test_semillas_y_agenda_se_ajustan_sin_perder_la_respuesta() -> None:
    pulso = _pulso_leah_lago(pulso_id=5, epoca="ep-421")
    dia = pulso["tiempo_juego"]["dia"]
    pulso["hechos"]["cuaderno"] = [{"dia": dia, "texto": "una"}]
    pulso["agenda"] = [{"hito": "Mon:900", "prosa": "el lago", "estado": "pendiente"}]
    esquema = estrechar_esquema(pulso)
    assert esquema["properties"]["semillas"]["maxItems"] == 1

    respuesta = {"semillas": [{"dia": dia, "texto": "dos"}, "tres"], "agenda": {"Mon:900": "cumplido"}}
    reparada, _ = reparar_respuesta(pulso, respuesta, esquema)
    assert reparada == {"semillas": ["dos"], "agenda": [{"hito": "Mon:900", "estado": "cumplido"}]}
    assert respuesta["agenda"] == {"Mon:900": "cumplido"}, "no muta la original"

    pulso["hechos"]["cuaderno"].append({"dia": dia, "texto": "dos"})
    lleno = estrechar_esquema(pulso)
    assert "semillas" not in lleno["properties"]
    assert reparar_respuesta(pulso, respuesta, lleno)[1] == ["semillas"]
    assert "omite el campo `semillas`" in ensamblar_prompt("voz", {**pulso, "hechos": {**pulso["hechos"], "formatos_obra": ["boceto"]}}).usuario


def test_solo_se_renuncia_a_campos_sin_efectos_sociales(tmp_path: Path) -> None:
    respuesta = {"pensamiento": "x", "obra": {}, "actos": []}
    assert omitir_prescindibles(respuesta, ["obra/accion: mal"]) == ({"pensamiento": "x", "actos": []}, ["obra"])
    assert omitir_prescindibles(respuesta, ["obra/accion: mal", "actos/0: mal"]) is None
    assert omitir_prescindibles(respuesta, ["(raíz): 'pensamiento' is a required property"]) is None

    mala = {"pensamiento": "La luz cae despacio.", "obra": {"accion": "trabajar"}}
    ciclo, motor, modelo, eventos = _ciclo(tmp_path, [_pulso_boceto(["trabajar", "abandonar"])], [mala, mala])
    assert ciclo.ejecutar_paso()[0].estado == "aceptada"
    assert len(modelo.llamadas) == 2, "primero se le pide que lo corrija"
    assert "obra" not in motor.respuestas_recibidas[0]
    assert [e["tipo"] for e in eventos()] == ["reintento_local", "campo_omitido", "pensamiento_aceptado"]


def test_el_sprite_se_sube_tambien_si_el_cierre_llega_en_una_reformulacion(tmp_path: Path) -> None:
    pulso = _pulso_boceto(["cerrar", "abandonar"], fase="revision")
    motor = MotorSimulado(epoca="ep-421")
    motor.pulsos = [pulso]
    resultados = iter([
        {"estado": "rechazada", "motivos": [{"codigo": "mencion_no_anclada", "campo": "obra.decision.nota", "prosa": "no"}]},
        {"estado": "aceptada", "obra_id": "leah-0006"},
    ])
    motor.al_recibir_respuesta = lambda _: next(resultados)
    subidos: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sprite"):
            subidos.append(request.url.path)
            return httpx.Response(200, json={"estado": "terminada"})
        return motor.handler(request)

    cierre = {"pensamiento": "Ya dice lo que quería.", "obra": {"accion": "cerrar", "decision": _decision_anclada()}}
    critica = {"aceptada": True, "nota": "respira bien"}
    ciclo = CicloMente(
        ClienteMotor(transport=httpx.MockTransport(handler)),
        FakeLLM([cierre, critica, cierre, critica]),
        VOZ_LEAH,
        almacen_cursor=AlmacenCursor(tmp_path / "cursor.json"),
    )
    assert ciclo.ejecutar_paso()[0].estado == "aceptada"
    assert subidos == ["/api/v1/obras/leah-0006/sprite"]
    assert ciclo._sprites_pendientes == {}


def _rechazo(codigo: str, campo: str) -> dict[str, Any]:
    return {"estado": "rechazada", "motivos": [{"codigo": codigo, "campo": campo, "prosa": "no"}]}


@pytest.mark.parametrize(
    ("codigo", "campo"), [("cupo_semillas_dia", "semillas"), ("mencion_no_anclada", "semillas[0]")]
)
def test_si_el_motor_solo_rechaza_el_cuaderno_se_reenvia_sin_el(tmp_path: Path, codigo: str, campo: str) -> None:
    pulso = _pulso_leah_lago(pulso_id=7, epoca="ep-421")
    ciclo, motor, modelo, eventos = _ciclo(
        tmp_path, [pulso], [{"pensamiento": "El agua está quieta.", "semillas": ["el agua quieta", "la orilla"]}]
    )
    motor.al_recibir_respuesta = lambda r: _rechazo(codigo, campo) if "semillas" in r else {"estado": "aceptada"}

    resultado = ciclo.ejecutar_paso()[0]
    assert resultado.estado == "aceptada"
    assert resultado.respuesta is not None and "semillas" not in resultado.respuesta
    assert len(modelo.llamadas) == 1, "no hace falta otra llamada al modelo"
    assert [e["errores"] for e in eventos() if e["tipo"] == "campo_omitido"] == [[f"{campo}: {codigo}"]]


def test_un_paso_de_obra_rechazado_se_reformula_antes_de_renunciar_a_el(tmp_path: Path) -> None:
    pulso = _pulso_boceto(["trabajar", "abandonar"])
    paso = {"pensamiento": "Sigo.", "obra": {"accion": "trabajar", "instruccion_visual": "vetas junto al agua"}}
    ciclo, motor, modelo, _ = _ciclo(tmp_path, [pulso], [paso, paso])
    motor.al_recibir_respuesta = lambda r: (
        _rechazo("mencion_no_anclada", "obra.instruccion_visual") if "obra" in r else {"estado": "aceptada"}
    )

    assert ciclo.ejecutar_paso()[0].estado == "aceptada"
    assert len(modelo.llamadas) == 2
    assert ["obra" in r for r in motor.respuestas_recibidas] == [True, True, False]


@pytest.mark.parametrize("rechazo", [("lugar_ocupado", "plan[0]"), ("pulso_obsoleto", "basada_en")])
def test_lo_que_no_es_prescindible_sigue_siendo_todo_o_nada(tmp_path: Path, rechazo: tuple[str, str]) -> None:
    respuesta = {"pensamiento": "El agua está quieta.", "semillas": ["el agua quieta"]}
    ciclo, motor, _, _ = _ciclo(tmp_path, [_pulso_leah_lago(pulso_id=8, epoca="ep-421")], [respuesta, respuesta])
    motor.al_recibir_respuesta = lambda _: _rechazo(*rechazo)

    assert ciclo.ejecutar_paso()[0].estado == "rechazada_motor"
    assert all("semillas" in r for r in motor.respuestas_recibidas)


def test_los_rotulos_del_plan_no_entran_en_la_obra() -> None:
    plan = [{"id": "intro"}, {"id": "light_patterns"}, {"id": "orilla"}]
    texto = "Whispers\n\n## Intro\nThe sea.\n\n**Part 2:** The salt.\n\nLight_patterns: The gold.\n\nOrilla\n\nConclusion\nIt ends: slowly."
    assert quitar_encabezados(texto, plan) == "Whispers\n\nThe sea.\n\nThe salt.\n\nThe gold.\n\nOrilla\n\nIt ends: slowly."


def test_el_prompt_no_repite_el_texto_de_la_obra_en_los_hechos() -> None:
    pulso = _pulso_con_taller(9, "ep-421", "borrador", ["trabajar", "abandonar"])
    usuario = ensamblar_prompt("voz", pulso).usuario
    assert usuario.count("la orilla guarda la sal") == 1
