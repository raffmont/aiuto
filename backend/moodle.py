from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring

from .ingestion import html_text
from .questions import Item, rubric


def imported(data, language):
    root = fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if root.tag != "quiz":
        raise ValueError("Expected a Moodle quiz XML file")
    category = ""
    items, flagged = [], []
    for node in root.findall("question"):
        kind = node.get("type")
        title = node.findtext("name/text") or "Untitled"
        if kind == "category":
            category = (node.findtext("category/text") or "").strip()
            continue
        if kind not in {"multichoice", "truefalse", "essay"}:
            flagged.append({"type": kind, "name": title, "category": category,
                            "xml": ET.tostring(node, encoding="unicode")})
            continue
        try:
            options = [
                {"text": html_text(option.findtext("text") or ""), "fraction": float(option.get("fraction", "0")),
                 "feedback": html_text(option.findtext("feedback/text") or "")}
                for option in node.findall("answer")
            ] if kind != "essay" else []
            answer = (html_text(node.findtext("graderinfo/text") or "") if kind == "essay"
                      else "; ".join(o["text"] for o in options if o["fraction"] > 0))
            subtype = ("single" if node.findtext("single", "true").lower() in {"true", "1"} else "multiple")
            items.append(Item(
                kind=subtype if kind == "multichoice" else kind, title=title, language=language,
                prompt=html_text(node.findtext("questiontext/text") or ""), category=category, options=options,
                feedback=html_text(node.findtext("generalfeedback/text") or ""),
                answer=answer or "Professor review required", rubric=rubric(language),
            ))
        except ValueError as exc:
            flagged.append({"type": kind, "name": title, "category": category, "reason": str(exc),
                            "xml": ET.tostring(node, encoding="unicode")})
    return items, flagged


def child(node, key, value, **attributes):
    ET.SubElement(node, key, attributes).text = value


def formatted(node, key, value, fmt="plain_text"):
    section = ET.SubElement(node, key, {"format": fmt})
    child(section, "text", value)


def exported(items):
    quiz = ET.Element("quiz")
    active = None
    for item in items:
        category = item["category"] or "$course$/top/AIuto"
        if category != active:
            cat = ET.SubElement(quiz, "question", type="category")
            child(ET.SubElement(cat, "category"), "text", category)
            active = category
        kind = item["kind"]
        node = ET.SubElement(quiz, "question", type={
            "single": "multichoice", "multiple": "multichoice", "oral": "essay"
        }.get(kind, kind))
        child(ET.SubElement(node, "name"), "text", item["title"])
        formatted(node, "questiontext", item["prompt"])
        formatted(node, "generalfeedback", item["feedback"])
        if kind in {"single", "multiple"}:
            child(node, "single", "true" if kind == "single" else "false")
        if kind in {"essay", "oral"}:
            child(node, "responseformat", "editor")
            child(node, "responserequired", "1")
            child(node, "responsefieldlines", "10")
            child(node, "attachments", "0")
            formatted(node, "graderinfo", item["answer"])
        for option in item["options"]:
            option_node = ET.SubElement(node, "answer", fraction=format(option["fraction"], "g"), format="plain_text")
            child(option_node, "text", option["text"])
            formatted(option_node, "feedback", option["feedback"])
    ET.indent(quiz)
    return ET.tostring(quiz, encoding="utf-8", xml_declaration=True)
