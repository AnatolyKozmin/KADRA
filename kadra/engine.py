import io
import json
import re
import zipfile
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape

from cryptography.fernet import Fernet
from . import settings
from docx import Document as WordDocument
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from .ocr import extract_image, extract_pdf

FIELDS = {"employer":"Работодатель","employee":"Работник","position":"Должность","salary":"Оклад","dates":"Даты","work_mode":"Режим работы"}
PATTERNS = {"employer":r"работодатель","employee":r"работник","position":r"должность","salary":r"(?:должностной )?оклад","dates":r"(?:дата начала работы|дата заключения|дата)","work_mode":r"(?:режим рабочего времени|режим работы|график работы)"}

def seal(raw):
    return Fernet(settings.FILE_KEY).encrypt(raw)

def unseal(raw):
    return Fernet(settings.FILE_KEY).decrypt(bytes(raw))

def pack(value):
    return seal(json.dumps(value, ensure_ascii=False).encode())

def unpack(raw):
    return json.loads(unseal(raw))

def extract(data, suffix):
    pages = []
    unreadable_pages = []
    if suffix == "docx":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 45_000_000:
                raise ValueError("Слишком большой распакованный DOCX.")
        doc = WordDocument(io.BytesIO(data))
        for block in doc.iter_inner_content():
            if hasattr(block, "rows"):
                pages.extend(" | ".join(cell.text for cell in row.cells) for row in block.rows)
            else:
                pages.append(block.text)
    elif suffix == "pdf":
        pages, unreadable_pages = extract_pdf(data)
    else:
        pages.append(extract_image(data))
    text = "\n".join(pages).replace("\r","").strip()
    if not text:
        raise ValueError("Текст не распознан. Загрузите более чёткую копию.")
    if len(text) > 300_000:
        raise ValueError("Текст превышает лимит 300 000 символов.")
    result = extract_fields(text)
    if unreadable_pages:
        result["unreadable_pages"] = unreadable_pages
    return result

def extract_fields(text):
    fields = {}
    for key, pattern in PATTERNS.items():
        match = re.search(r"(?im)^\s*" + pattern + r"\s*[:—–-]\s*([^\n]{1,240})", text)
        fields[key] = match.group(1).strip() if match else ""
    return {"text":text,"fields":fields}

def expression(expr, values, uncertain):
    if not expr:
        return True
    if "all" in expr or "any" in expr:
        op = "all" if "all" in expr else "any"
        parts = [expression(x,values,uncertain) for x in expr[op]]
        decisive = op == "any"
        if decisive in parts:
            return decisive
        return None if None in parts else not decisive
    field = expr["field"]
    if field in uncertain or field not in values:
        return None
    value = values[field]
    return bool(str(value).strip()) if expr["op"] == "present" else value == expr["value"]

def validate_expr(expr, optional=False, depth=0):
    if optional and expr == {}:
        return
    if not isinstance(expr,dict) or depth > 8:
        raise ValueError("Некорректное выражение")
    for op in ("all","any"):
        if op in expr:
            if set(expr) != {op} or not isinstance(expr[op],list) or not 1 <= len(expr[op]) <= 20:
                raise ValueError("Некорректная группа условий")
            for part in expr[op]:
                validate_expr(part,depth=depth+1)
            return
    known = {"document."+k for k in FIELDS} | {"company."+k for k in ("size","industry","schedule","has_remote","has_part_time")}
    if expr.get("field") not in known or expr.get("op") not in ("eq","present") or (expr["op"]=="eq" and "value" not in expr):
        raise ValueError("Неизвестное поле или операция")

def explain(rule):
    # Retrieval is restricted to the approved passage attached to this rule version.
    if not rule.source or not rule.excerpt.strip():
        return None
    if settings.MODEL_URL and settings.MODEL_NAME:
        prompt = {"article":rule.article,"source":rule.source,"passage":rule.excerpt,"question":rule.title}
        body = {"model":settings.MODEL_NAME,"messages":[{"role":"system","content":"Поясни правило одним предложением только по отрывку. Верни JSON с ключами explanation, source и дословной непустой quote."},{"role":"user","content":json.dumps(prompt,ensure_ascii=False)}],"temperature":0}
        try:
            request = Request(settings.MODEL_URL,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
            with urlopen(request,timeout=4) as response:
                answer = json.loads(json.load(response)["choices"][0]["message"]["content"])
            if answer["source"] == rule.source and answer["quote"].strip() and answer["quote"] in rule.excerpt and isinstance(answer["explanation"],str):
                return answer["explanation"][:2000]
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass
    return rule.excerpt

def evaluate(rules, profile, extracted, uncertain):
    values = {"company."+k:v for k,v in profile.items()} | {"document."+k:v for k,v in extracted["fields"].items()}
    counts = dict(passed=0, skipped=0, unknown=0)
    findings, versions = [], []
    for rule in rules:
        versions.append([rule.code,rule.version])
        applies = expression(rule.condition,values,uncertain)
        ok = expression(rule.assertion,values,uncertain) if applies is True else None
        if applies is False:
            counts["skipped"] += 1
        elif applies is None or ok is None:
            counts["unknown"] += 1
        elif ok:
            counts["passed"] += 1
        else:
            explanation = explain(rule)
            if not explanation:
                counts["unknown"] += 1
                continue
            field = rule.assertion.get("field","").removeprefix("document.")
            value = extracted["fields"].get(field)
            line = next((s for s in extracted["text"].splitlines() if value and value in s),None)
            findings.append(dict(title=rule.title,severity=rule.severity,source=rule.source,article=rule.article,explanation=explanation,consequence=rule.consequence,remedy=rule.remedy,evidence=line or "Проверен подтверждённый текст договора. Условие не подтверждено.",code=rule.code,version=rule.version))
    findings.sort(key=lambda f: ["high","medium","low"].index(f["severity"]))
    return dict(findings=findings,versions=versions,**counts)

def render_pdf(report):
    import os
    pdfmetrics.registerFont(TTFont("Kadra", os.getenv("KADRA_FONT","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")))
    buf = io.BytesIO()
    style = ParagraphStyle("body",fontName="Kadra",fontSize=10,leading=15)
    lines = ["КАДРА · Отчёт проверки",f"Применено версий правил: {len(report['versions'])}. Пройдено: {report['passed']}. Неприменимо: {report['skipped']}. Требует уточнения: {report['unknown']}.",f"Замечаний: {len(report['findings'])}"]
    if not report["versions"]:
        lines.append("Нет опубликованных правил. Документ не оценён.")
    for f in report["findings"]:
        lines.extend([f["title"],f["severity"],f["evidence"],f["article"],f["source"],f["explanation"],"Последствие — "+f["consequence"],"Как исправить — "+f["remedy"]])
    story = []
    for line in lines:
        story.extend([Paragraph(escape(line),style),Spacer(1,2*mm)])
    SimpleDocTemplate(buf,title="КАДРА").build(story)
    return buf.getvalue()
