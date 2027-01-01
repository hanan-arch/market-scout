"""Turn a Jinja template into a page: a report in output/, or the body of an email."""
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from scout.core.warehouse import ROOT


def money(value, signed=False):
    if value is None:
        return "n/a"
    value = round(value)            # first, so -0.4 does not print as -$0
    sign = "-" if value < 0 else ("+" if signed and value > 0 else "")
    return f"{sign}${abs(value):,.0f}"


def percent(value, digits=1):
    return "n/a" if value is None else f"{100 * value:.{digits}f}%"


def build(template, **values):
    env = Environment(loader=FileSystemLoader(ROOT / "scout" / "templates"),
                      autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.filters.update(money=money, percent=percent)
    return env.get_template(template).render(**values)


def render(template, path, **values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(template, **values), encoding="utf-8")
    return str(path)
