"""Limited static preview helpers. NOT Django template-engine execution."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "planner/templates"


def expand_includes(path, *, depth=0):
    if depth > 12:
        raise ValueError("Preview include nesting is too deep.")
    path = Path(path).resolve()
    if not path.is_relative_to(TEMPLATES.resolve()):
        raise ValueError("Preview includes must remain in the template directory.")
    html = path.read_text(encoding="utf-8")
    return re.sub(r'{%\s*include\s+"([^"]+)"\s*%}',
                  lambda m: expand_includes(TEMPLATES / m[1], depth=depth + 1), html)


def form_preview(*, demo=True):
    html = expand_includes(TEMPLATES / "planner/index.html")
    def branch(match):
        alternatives = match[1].split("{% else %}")
        return alternatives[0] if demo else alternatives[1] if len(alternatives) == 2 else ""
    html = re.sub(r"{% if demo_mode %}(.*?){% endif %}", branch, html, flags=re.S)
    html = html.replace("{% load static %}", "")
    for filename in ("app.css", "form.js"):
        html = html.replace("{% static 'planner/" + filename + "' %}", "assets/" + filename)
    if "{%" in html or "{{" in html:
        raise ValueError("Unexpanded template tags in static preview.")
    return html
