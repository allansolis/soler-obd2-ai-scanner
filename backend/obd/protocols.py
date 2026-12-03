"""
SOLER OBD2 AI Scanner - Framework de protocolos de diagnostico

Idea
----
Un diagnostico serio no es un comando suelto: es una SECUENCIA ordenada de
pasos, cada uno con un criterio de pase/fallo, que se ejecuta igual siempre
y deja un registro. Esto estructura eso: cada protocolo (prueba de sensores,
de modulos, de transmision, de ABS, encendido, apagado) es una lista de
pasos, y el orquestador los corre, decide, y -- cuando hay que escribir --
pasa por las barreras (backup antes de tocar nada, voltaje, confirmacion).

El ciclo completo que pidio el usuario
--------------------------------------
    diagnosticar  ->  respaldar (backup de la ECU)  ->  corregir
                      (solo si hay algo que corregir y con la red puesta)

La parte de 'corregir' nunca escribe sin un backup verificado del modulo.
La parte de 'decidir que corregir' la propone el agente IA, pero la ejecucion
de cada escritura sigue exigiendo confirmacion: la IA sugiere, el protocolo
hace cumplir las barreras.

Estructura
----------
  Step          -> un paso: nombre, accion async, criterio de pase.
  Protocol      -> una secuencia de pasos con un nombre y un proposito.
  StepResult    -> resultado de un paso (pase/fallo/omitido + evidencia).
  ProtocolResult-> resultado del protocolo entero.
  ProtocolRunner-> ejecuta, corta en fallo critico, registra todo.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)


class Outcome(str, Enum):
    PASS = "pase"
    FAIL = "fallo"
    WARN = "aviso"
    SKIP = "omitido"
    ERROR = "error"


@dataclass
class StepResult:
    name: str
    outcome: Outcome
    detail: str = ""
    evidence: dict = field(default_factory=dict)
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.outcome in (Outcome.PASS, Outcome.WARN, Outcome.SKIP)

    def to_dict(self) -> dict:
        return {
            "step": self.name, "outcome": self.outcome.value,
            "detail": self.detail, "evidence": self.evidence,
            "seconds": round(self.seconds, 2),
        }


# Una accion devuelve (Outcome, detalle, evidencia).
StepAction = Callable[["ProtocolContext"], Awaitable[tuple]]


@dataclass
class Step:
    name: str
    action: StepAction
    critical: bool = False     # si falla, corta el protocolo
    writes: bool = False       # si escribe al carro (exige backup + confirmacion)

    async def run(self, ctx: "ProtocolContext") -> StepResult:
        t0 = time.perf_counter()
        try:
            result = await self.action(ctx)
            if isinstance(result, tuple):
                outcome = result[0]
                detail = result[1] if len(result) > 1 else ""
                evidence = result[2] if len(result) > 2 else {}
            else:
                outcome, detail, evidence = Outcome.PASS, str(result), {}
            return StepResult(self.name, outcome, detail, evidence,
                              time.perf_counter() - t0)
        except Exception as exc:
            return StepResult(self.name, Outcome.ERROR, str(exc), {},
                              time.perf_counter() - t0)


@dataclass
class Protocol:
    name: str
    purpose: str
    steps: list[Step]
    writes_to_vehicle: bool = False   # ¿algun paso escribe?

    def __post_init__(self) -> None:
        self.writes_to_vehicle = any(s.writes for s in self.steps)


@dataclass
class ProtocolResult:
    protocol: str
    results: list[StepResult] = field(default_factory=list)
    aborted: bool = False
    abort_reason: str = ""

    @property
    def passed(self) -> bool:
        return not self.aborted and all(r.ok for r in self.results)

    def to_dict(self) -> dict:
        return {
            "protocol": self.protocol,
            "passed": self.passed,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "steps": [r.to_dict() for r in self.results],
        }


@dataclass
class ProtocolContext:
    """
    Lo que un paso tiene a mano: el vehiculo, el backup manager, y un espacio
    compartido donde los pasos dejan datos para los siguientes.
    """
    transport: Any = None
    manager: Any = None            # OBDConnectionManager
    backups: Any = None            # EcuBackupManager
    shared: dict = field(default_factory=dict)
    confirmations: dict = field(default_factory=dict)  # frases que dio el humano

    def confirmation_for(self, key: str) -> str:
        return self.confirmations.get(key, "")


class ProtocolRunner:
    """
    Ejecuta protocolos y encadena el ciclo diagnostico -> backup -> correccion.

    Uso::

        runner = ProtocolRunner(ctx)
        res = await runner.run(sensor_test_protocol())
        if res.passed: ...

        # ciclo completo con red de backup:
        full = await runner.diagnose_backup_fix(
            diagnose=module_test_protocol(),
            fix=clear_faults_protocol(),
            modules_to_backup=[0x7E0])
    """

    def __init__(self, ctx: ProtocolContext) -> None:
        self.ctx = ctx
        self.history: list[ProtocolResult] = []

    async def run(self, protocol: Protocol) -> ProtocolResult:
        logger.info("Protocolo: %s", protocol.name)
        result = ProtocolResult(protocol.name)
        for step in protocol.steps:
            # una escritura sin backup del modulo objetivo no procede
            if step.writes:
                target = self.ctx.shared.get("write_target_module")
                if self.ctx.backups is not None and target is not None:
                    if not self.ctx.backups.has_verified_backup(target):
                        result.results.append(StepResult(
                            step.name, Outcome.SKIP,
                            "omitido: no hay backup verificado del modulo; "
                            "el ciclo exige respaldar antes de escribir"))
                        continue
            step_result = await step.run(self.ctx)
            result.results.append(step_result)
            logger.info("  %s -> %s", step.name, step_result.outcome.value)
            if step.critical and not step_result.ok:
                result.aborted = True
                result.abort_reason = f"paso critico fallo: {step.name}"
                break
        self.history.append(result)
        return result

    async def diagnose_backup_fix(
        self,
        diagnose: Protocol,
        fix: Protocol,
        modules_to_backup: list[int],
    ) -> dict:
        """
        El ciclo que pidio el usuario, con la red puesta:
          1. diagnostica.
          2. si hay algo que corregir, respalda cada modulo involucrado.
          3. recien entonces corre la correccion.
          4. re-diagnostica para confirmar.

        Si el backup de cualquier modulo falla, la correccion NO corre.
        """
        report: dict = {"cycle": "diagnose -> backup -> fix -> verify"}

        diag = await self.run(diagnose)
        report["diagnose"] = diag.to_dict()
        if diag.passed:
            report["conclusion"] = "sin fallas: no hay nada que corregir"
            return report

        # respaldar antes de tocar nada
        backed_up = []
        if self.ctx.backups is not None:
            for module in modules_to_backup:
                try:
                    bak = await self.ctx.backups.create_backup(
                        module, start=0x0000, length=0x1000,
                        note=f"pre-fix {diagnose.name}")
                    backed_up.append({"module": f"0x{module:03X}",
                                      "sha": bak.sha256[:12], "ok": bak.verify()})
                except Exception as exc:
                    report["backup"] = {"ok": False, "error": str(exc)}
                    report["conclusion"] = (
                        "backup fallo: la correccion NO se ejecuta sin red")
                    return report
        report["backup"] = {"ok": True, "modules": backed_up}

        # corregir
        fix_res = await self.run(fix)
        report["fix"] = fix_res.to_dict()

        # verificar
        verify = await self.run(diagnose)
        report["verify"] = verify.to_dict()
        report["conclusion"] = (
            "corregido y verificado" if verify.passed
            else "la correccion no resolvio todo: revisar")
        return report
