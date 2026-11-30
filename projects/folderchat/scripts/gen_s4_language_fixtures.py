#!/usr/bin/env python3
"""Generate the S4 language fixtures (synthetic, fictional, deterministic):

  fixtures/corpus_es/   4 synthetic Spanish policy documents (the fictional
                        Meridian Freight Co. Spanish operations).
  fixtures/qa_es.jsonl  20 answerable questions with gold answers + verbatim
                        gold spans, 6 unanswerable (gold appears nowhere in
                        the Spanish corpus).
  fixtures/corpus_ja/   3 synthetic Japanese policy documents.
  fixtures/qa_ja.jsonl  10 answerable questions with gold answers + verbatim
                        gold spans, 4 unanswerable.

Same discipline as scripts/gen_fixtures.py: every gold span is validated to
appear VERBATIM in its source file, and every unanswerable gold phrase is
validated to appear NOWHERE in that language's corpus. All content is
synthetic and written for this project (provenance: synthetic, no license
restrictions). Each per-language eval indexes ONLY that language's corpus, so
'unanswerable' means 'not answerable from that language's corpus' (the
per-language eval isolates the language; a mixed-language index is the
real-world case and is covered by the app-level tests).

Run from the project root:  python3 scripts/gen_s4_language_fixtures.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CORPUS_ES = ROOT / "fixtures" / "corpus_es"
CORPUS_JA = ROOT / "fixtures" / "corpus_ja"
QA_ES = ROOT / "fixtures" / "qa_es.jsonl"
QA_JA = ROOT / "fixtures" / "qa_ja.jsonl"

# ------------------------------------------------------------------ Spanish --

# Each fact: (file, gold span sentence(s) appearing verbatim in that file,
#             list of (question, gold answer) pairs)
ES_FACTS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("politica_viajes_2026.md",
     "El reembolso de gastos de viaje está limitado a 500 dólares por viaje.",
     [("¿Cuál es el límite de reembolso de gastos de viaje?", "500 dólares por viaje"),
      ("¿Hasta cuánto se reembolsan los gastos de viaje?", "500 dólares por viaje")]),
    ("politica_viajes_2026.md",
     "El per diem nacional estándar es de 65 dólares por día.",
     [("¿Cuánto es el per diem nacional estándar?", "65 dólares por día")]),
    ("politica_viajes_2026.md",
     "Todos los vuelos deben reservarse en clase económica.",
     [("¿En qué clase deben reservarse los vuelos?", "clase económica")]),
    ("politica_viajes_2026.md",
     "Los informes de gastos deben presentarse dentro de los 30 días siguientes al viaje.",
     [("¿Dentro de cuántos días deben presentarse los informes de gastos?", "30 días")]),
    ("politica_viajes_2026.md",
     "Los recibos son obligatorios para todo gasto superior a 25 dólares.",
     [("¿Para qué gastos son obligatorios los recibos?", "gastos superiores a 25 dólares")]),
    ("politica_viajes_2026.md",
     "Los coches de alquiler deben devolverse con el depósito lleno.",
     [("¿Cómo deben devolverse los coches de alquiler?", "con el depósito lleno")]),
    ("politica_viajes_2026.md",
     "Los vuelos de más de 6 horas permiten reservar clase económica premium.",
     [("¿Qué clase está permitida en vuelos de más de 6 horas?", "clase económica premium")]),
    ("politica_teletrabajo.md",
     "La política de trabajo híbrido exige un mínimo de 2 días de oficina por semana.",
     [("¿Cuántos días de oficina por semana exige el trabajo híbrido?", "2 días por semana")]),
    ("politica_teletrabajo.md",
     "Los puestos completamente remotos requieren una lista de verificación de seguridad de oficina en casa firmada.",
     [("¿Qué requieren los puestos completamente remotos?", "una lista de verificación firmada")]),
    ("politica_teletrabajo.md",
     "La ayuda para gastos de internet es de 300 dólares al año.",
     [("¿Cuánto es la ayuda para gastos de internet?", "300 dólares al año")]),
    ("politica_teletrabajo.md",
     "Las solicitudes de teletrabajo las aprueba el jefe directo del empleado.",
     [("¿Quién aprueba las solicitudes de teletrabajo?", "el jefe directo")]),
    ("politica_teletrabajo.md",
     "Las reuniones del equipo se documentan en la carpeta compartida del departamento.",
     [("¿Dónde se documentan las reuniones del equipo?", "en la carpeta compartida del departamento")]),
    ("calendario_festivos_2026.md",
     "La oficina permanece cerrada del 24 al 26 de diciembre de 2026.",
     [("¿Cuándo está cerrada la oficina en diciembre?", "del 24 al 26 de diciembre de 2026")]),
    ("calendario_festivos_2026.md",
     "Los días de fiesta oficiales de 2026 son 11 en total.",
     [("¿Cuántos días de fiesta oficiales hay en 2026?", "11")]),
    ("calendario_festivos_2026.md",
     "El turno de guardia de las fiestas se publica con dos semanas de antelación.",
     [("¿Con cuánta antelación se publica el turno de guardia de las fiestas?", "dos semanas")]),
    ("faq_gastos.md",
     "Las tarifas de aparcamiento del aeropuerto se reembolsan solo con recibo.",
     [("¿Se reembolsan las tarifas de aparcamiento del aeropuerto?", "solo con recibo")]),
    ("faq_gastos.md",
     "Las propinas razonables se reembolsan hasta un máximo de 20 dólares por día.",
     [("¿Hasta cuánto se reembolsan las propinas?", "20 dólares por día")]),
    ("faq_gastos.md",
     "Los gastos sin recibo no se reembolsan en ningún caso.",
     [("¿Qué pasa con los gastos sin recibo?", "no se reembolsan")]),
    ("faq_gastos.md",
     "Las reclamaciones de gastos se revisan en un plazo de 10 días hábiles.",
     [("¿En qué plazo se revisan las reclamaciones de gastos?", "10 días hábiles")]),
    ("faq_gastos.md",
     "El número de proyecto obligatorio se solicita al departamento de finanzas.",
     [("¿Dónde se solicita el número de proyecto obligatorio?", "al departamento de finanzas")]),
]

ES_UNANSWERABLE: list[tuple[str, str]] = [
    ("¿Cuál es el menú de la cafetería esta semana?", "el menú de la cafetería"),
    ("¿Cuánto cuesta el aparcamiento para visitantes?", "el aparcamiento para visitantes"),
    ("¿Quién es el Director General de Meridian Freight?", "el Director General"),
    ("¿Qué marca de portátiles usa la empresa?", "la marca de portátiles"),
    ("¿Dónde está la oficina de Madrid?", "la oficina de Madrid"),
    ("¿Cuál es la política de mascotas en la oficina?", "la política de mascotas"),
]

ES_DOC_BODIES: dict[str, str] = {
    "politica_viajes_2026.md": """\
# Política de viajes 2026

Este documento describe las normas de la empresa para los gastos de viaje.
Se aplica a todos los empleados de las operaciones en español.

## Límites

El reembolso de gastos de viaje está limitado a 500 dólares por viaje.

El per diem nacional estándar es de 65 dólares por día.

## Vuelos y coches

Todos los vuelos deben reservarse en clase económica.

Los coches de alquiler deben devolverse con el depósito lleno.

Los vuelos de más de 6 horas permiten reservar clase económica premium.

## Informes

Los informes de gastos deben presentarse dentro de los 30 días siguientes al viaje.

Los recibos son obligatorios para todo gasto superior a 25 dólares.

Las reservas de viaje requieren la aprobación del jefe directo del empleado.
""",
    "politica_teletrabajo.md": """\
# Política de teletrabajo

La política de teletrabajo regula el trabajo híbrido y remoto.

## Trabajo híbrido

La política de trabajo híbrido exige un mínimo de 2 días de oficina por semana.

Los puestos completamente remotos requieren una lista de verificación de seguridad de oficina en casa firmada.

## Ayudas

La ayuda para gastos de internet es de 300 dólares al año.

## Aprobaciones

Las solicitudes de teletrabajo las aprueba el jefe directo del empleado.

Las reuniones del equipo se documentan en la carpeta compartida del departamento.
""",
    "calendario_festivos_2026.md": """\
# Calendario de festivos 2026

El calendario de festivos de las operaciones en español para el año 2026.

## Cierre de oficinas

La oficina permanece cerrada del 24 al 26 de diciembre de 2026.

Los días de fiesta oficiales de 2026 son 11 en total.

## Guardias

El turno de guardia de las fiestas se publica con dos semanas de antelación.

Los cambios de turno deben comunicarse por correo electrónico al equipo.
""",
    "faq_gastos.md": """\
# Preguntas frecuentes sobre gastos

Respuestas a las preguntas más habituales sobre la herramienta de gastos.

## Reembolsos

Las tarifas de aparcamiento del aeropuerto se reembolsan solo con recibo.

Las propinas razonables se reembolsan hasta un máximo de 20 dólares por día.

Los gastos sin recibo no se reembolsan en ningún caso.

## Revisión

Las reclamaciones de gastos se revisan en un plazo de 10 días hábiles.

El número de proyecto obligatorio se solicita al departamento de finanzas.
""",
}

# ------------------------------------------------------------------ Japanese --

JA_FACTS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("出張費精算ポリシー_2026.md",
     "出張費の返金上限は旅行ごとに500ドルです。",
     [("出張費の返金上限はいくらですか？", "旅行ごとに500ドル")]),
    ("出張費精算ポリシー_2026.md",
     "国内出張の標準日当は1日65ドルです。",
     [("国内出張の標準日当はいくらですか？", "1日65ドル")]),
    ("出張費精算ポリシー_2026.md",
     "すべての航空便はエコノミークラスで予約しなければなりません。",
     [("航空便はどのクラスで予約しなければなりませんか？", "エコノミークラス")]),
    ("出張費精算ポリシー_2026.md",
     "経費報告書は出張後30日以内に提出してください。",
     [("経費報告書はいつまでに提出しますか？", "出張後30日以内")]),
    ("在宅勤務ポリシー.md",
     "ハイブリッド勤務では週2日以上の出社が必要です。",
     [("ハイブリッド勤務では何日出社が必要ですか？", "週2日以上")]),
    ("在宅勤務ポリシー.md",
     "完全リモートの職種には署名済みの自宅オフィス安全チェックリストが必要です。",
     [("完全リモートの職種には何が必要ですか？", "署名済みの自宅オフィス安全チェックリスト")]),
    ("在宅勤務ポリシー.md",
     "在宅勤務手当は年間300ドルです。",
     [("在宅勤務手当はいくらですか？", "年間300ドル")]),
    ("祝日カレンダー_2026.md",
     "事務所は2026年12月24日から26日まで閉鎖されます。",
     [("事務所は12月のいつ閉鎖されますか？", "12月24日から26日まで")]),
    ("祝日カレンダー_2026.md",
     "2026年の法定祝日は合計11日です。",
     [("2026年の法定祝日は何日ありますか？", "合計11日")]),
    ("祝日カレンダー_2026.md",
     "祝日の当番表は2週間前に発表されます。",
     [("祝日の当番表はいつ発表されますか？", "2週間前")]),
]

JA_UNANSWERABLE: list[tuple[str, str]] = [
    ("社員食堂の今週のメニューは何ですか？", "社員食堂のメニュー"),
    ("東京オフィスの住所はどこですか？", "東京オフィスの住所"),
    ("会社のロゴの色は何ですか？", "会社のロゴの色"),
    ("ノートパソコンのブランドは何ですか？", "ノートパソコンのブランド"),
]

JA_DOC_BODIES: dict[str, str] = {
    "出張費精算ポリシー_2026.md": """\
# 出張費精算ポリシー 2026

この文書は出張に伴う経費の会社規則を定めるものです。

## 上限と日当

出張費の返金上限は旅行ごとに500ドルです。

国内出張の標準日当は1日65ドルです。

## 航空便と経費報告

すべての航空便はエコノミークラスで予約しなければなりません。

経費報告書は出張後30日以内に提出してください。

25ドルを超えるすべての経費には領収書が必要です。
""",
    "在宅勤務ポリシー.md": """\
# 在宅勤務ポリシー

ハイブリッド勤務とリモート勤務の会社規則です。

## ハイブリッド勤務

ハイブリッド勤務では週2日以上の出社が必要です。

完全リモートの職種には署名済みの自宅オフィス安全チェックリストが必要です。

## 手当

在宅勤務手当は年間300ドルです。

在宅勤務の申請は直属の上司が承認します。
""",
    "祝日カレンダー_2026.md": """\
# 祝日カレンダー 2026

2026年の祝日と事務所閉鎖日のカレンダーです。

## 事務所の閉鎖

事務所は2026年12月24日から26日まで閉鎖されます。

2026年の法定祝日は合計11日です。

## 当番

祝日の当番表は2週間前に発表されます。

当番の変更はメールでチームに連絡してください。
""",
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _write_corpus(out_dir: pathlib.Path, bodies: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, body in bodies.items():
        (out_dir / name).write_text(body, encoding="utf-8")


def _write_qa(path: pathlib.Path, corpus: pathlib.Path, prefix: str, first_index: int,
              facts: list[tuple[str, str, list[tuple[str, str]]]],
              unanswerable: list[tuple[str, str]]) -> list[dict[str, object]]:
    corpus_text = {p.name: p.read_text(encoding="utf-8") for p in sorted(corpus.rglob("*")) if p.is_file()}
    all_text = "\n".join(corpus_text.values())
    lines: list[dict[str, object]] = []
    i = first_index
    for file, span, qa in facts:
        if _norm(span) not in _norm(corpus_text[file]):
            raise SystemExit(f"gold span not verbatim in {file}: {span!r}")
        for question, gold in qa:
            lines.append({"id": f"{prefix}{i:03d}", "type": "answerable", "question": question,
                          "gold_answer": gold, "gold_spans": [{"file": file, "span": span}]})
            i += 1
    for question, gold in unanswerable:
        if _norm(gold) in _norm(all_text):
            raise SystemExit(f"unanswerable gold appears in the corpus: {gold!r}")
        lines.append({"id": f"{prefix}{i:03d}", "type": "unanswerable", "question": question,
                      "gold_answer": gold, "gold_spans": []})
        i += 1
    path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    return lines


def main() -> int:
    _write_corpus(CORPUS_ES, ES_DOC_BODIES)
    _write_corpus(CORPUS_JA, JA_DOC_BODIES)
    es = _write_qa(QA_ES, CORPUS_ES, "qaes_", 0, ES_FACTS, ES_UNANSWERABLE)
    ja = _write_qa(QA_JA, CORPUS_JA, "qaja_", 0, JA_FACTS, JA_UNANSWERABLE)
    print(f"corpus_es: {len(ES_DOC_BODIES)} files; qa_es.jsonl: "
          f"{sum(1 for x in es if x['type'] == 'answerable')} answerable, "
          f"{sum(1 for x in es if x['type'] == 'unanswerable')} unanswerable")
    print(f"corpus_ja: {len(JA_DOC_BODIES)} files; qa_ja.jsonl: "
          f"{sum(1 for x in ja if x['type'] == 'answerable')} answerable, "
          f"{sum(1 for x in ja if x['type'] == 'unanswerable')} unanswerable")
    print("all gold spans validated verbatim; all unanswerable golds absent from the corpus")
    return 0


if __name__ == "__main__":
    sys.exit(main())
