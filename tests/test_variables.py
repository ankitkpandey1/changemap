"""Variables outside functions: what changed, and which functions use them."""

from __future__ import annotations

from typing import Any

import pytest

from changemap import outline
from conftest import Project, compare

API = """from fastapi import APIRouter

from shop import orders

router = APIRouter(prefix="/orders")


@router.get("/{order_id}/total")
def get_total(order_id: int):
    order = load(order_id)
    return {"total": orders.total(order), "label": orders.label(order)}


def load(order_id):
    return None
"""

ORDERS = """from shop import settings
from shop.settings import Limits, retries


def total(order):
    net = sum(line.price for line in order.lines)
    return net * (1 + settings.TAX_RATE)


def too_many(order):
    return len(order.lines) > settings.MAX_ITEMS


def label(order):
    return f"{total(order)} {settings.CURRENCY}"


def daily_cap():
    return Limits.per_day


def attempts():
    return retries
"""

# A file the change does not touch: one function reads a changed value, one writes a changed field.
REPORT = """from shop import settings
from shop.settings import Limits


def tax_line(net):
    return net * settings.TAX_RATE


def loosen():
    Limits.per_order = 99


def plain(net):
    return net
"""

SETTINGS = """import os

__all__ = ["TAX_RATE"]

TAX_RATE = 0.2
CURRENCY = "EUR"
MAX_ITEMS = 50
retries = 3
DEBUG = bool(os.environ.get("SHOP_DEBUG"))


class Limits:
    per_order = 10
    per_day = 100

    def allowed(self, n):
        return n <= self.per_order


def more_retries():
    global retries
    retries += 1
"""

BASE = {"shop/__init__.py": "", "shop/api.py": API, "shop/orders.py": ORDERS, "shop/report.py": REPORT}
HEAD = {
    "shop/orders.py": ORDERS.replace(' {settings.CURRENCY}"', '"')
    .replace("def daily_cap", "def weekly_cap")
    .replace("Limits.per_day", "Limits.per_week"),
    "shop/settings.py": SETTINGS.replace("TAX_RATE = 0.2\n", "TAX_RATE = 0.25\n")
    .replace('CURRENCY = "EUR"\n', "")
    .replace("retries = 3\n", "retries = 5\nTIMEOUT = 30\n")
    .replace("per_order = 10", "per_order = 12")
    .replace("per_day = 100", "per_week = 500"),
}


@pytest.fixture
def shop(project: Project) -> dict[str, Any]:
    base = project.commit({**BASE, "shop/settings.py": SETTINGS})
    return compare(project, base, project.commit(HEAD))


def _mod(data: dict[str, Any], name: str) -> tuple[str, dict[str, Any]]:
    return next((k, m) for k, m in data["mods"].items() if m.get("module") == name or m["name"] == name)


def _fns(data: dict[str, Any], name: str) -> dict[str, dict[str, Any]]:
    return {f["name"]: f for f in _mod(data, name)[1]["fns"]}


def test_a_changed_variable_is_listed_with_its_old_and_new_value(shop: dict[str, Any]) -> None:
    fns = _fns(shop, "shop.settings")
    variables = {n: (f["kind"], f["before"], f["now"]) for n, f in fns.items() if f.get("var")}
    assert variables == {
        "TAX_RATE": ("body", "TAX_RATE = 0.2", "TAX_RATE = 0.25"),
        "CURRENCY": ("gone", 'CURRENCY = "EUR"', None),
        "retries": ("body", "retries = 3", "retries = 5"),
        "TIMEOUT": ("new", None, "TIMEOUT = 30"),
        "Limits.per_order": ("body", "per_order = 10", "per_order = 12"),
        "Limits.per_day": ("gone", "per_day = 100", None),
        "Limits.per_week": ("new", None, "per_week = 500"),
    }


def test_a_variable_that_did_not_change_is_not_listed(shop: dict[str, Any]) -> None:
    fns = _fns(shop, "shop.settings")
    assert not {"MAX_ITEMS", "DEBUG", "__all__"} & set(fns)
    # a function next to changed variables is not edited by them
    assert "Limits.allowed" not in fns and "more_retries" not in fns


def test_a_variable_says_who_uses_it_on_each_side(shop: dict[str, Any]) -> None:
    fns = _fns(shop, "shop.settings")
    assert fns["TAX_RATE"]["used_now"] == ["shop.orders · total", "shop.report · tax_line"]
    assert fns["TAX_RATE"]["users"] == [2, 2]
    # where each of them uses it: the file, the line and the code, also in a file that was not edited
    assert fns["TAX_RATE"]["at_now"][1] == ["shop/report.py", 6, "return net * settings.TAX_RATE"]
    assert fns["CURRENCY"]["used_before"] == ["shop.orders · label"] and fns["CURRENCY"]["used_now"] == []
    assert fns["Limits.per_week"]["used_now"] == ["shop.orders · weekly_cap"]
    assert fns["TIMEOUT"]["users"] == [0, 0]


def test_a_function_that_writes_a_variable_uses_it(shop: dict[str, Any]) -> None:
    fns = _fns(shop, "shop.settings")
    assert fns["retries"]["used_now"] == ["shop.orders · attempts", "shop.settings · more_retries"]
    assert "shop.report · loosen" in fns["Limits.per_order"]["used_now"]
    assert "shop.settings · Limits.allowed" in fns["Limits.per_order"]["used_now"]


def test_a_reader_in_a_file_that_was_not_edited_is_joined_to_the_variable(shop: dict[str, Any]) -> None:
    settings, _ = _mod(shop, "shop.settings")
    # files that were not edited are one box for their package
    rest, mod = next((k, m) for k, m in shop["mods"].items() if m["status"] == "other")
    assert mod["fns"] == []
    edge = next(e for e in shop["edges"].values() if e["a"] == rest and e["b"] == settings)
    assert edge["uses"] == [["loosen", "Limits.per_order"], ["tax_line", "TAX_RATE"]]
    assert edge["before"] == edge["now"] == edge["uses"]
    assert not any("plain" in pair for e in shop["edges"].values() for pair in e["now"])


def test_an_edited_function_lists_the_changed_variables_it_uses(shop: dict[str, Any]) -> None:
    fns = _fns(shop, "shop.orders")
    assert fns["label"]["uses"] == ["shop.settings · CURRENCY"]
    assert fns["weekly_cap"]["uses"] == ["shop.settings · Limits.per_week"]


def test_uses_are_not_counted_as_calls(shop: dict[str, Any]) -> None:
    # the calls inside the drawn functions: get_total to load, total and label, and label to total. A use is no call.
    assert shop["reader"]["followed"] == 4 and shop["reader"]["missed"] == 0


def test_the_flow_of_a_route_ends_at_the_changed_variable(shop: dict[str, Any]) -> None:
    flow = next(f for f in shop["flows"] if f["kind"] == "route")
    assert [(s["fn"], s.get("v", False)) for s in flow["now"]] == [
        ("get_total", False),
        ("load", False),
        ("label", False),
        ("total", False),
        ("TAX_RATE", True),
    ]
    assert ("CURRENCY", True) in [(s["fn"], s.get("v", False)) for s in flow["before"]]


def test_variables_no_part_uses_alone_are_one_part(shop: dict[str, Any]) -> None:
    part = next(f for f in shop["flows"] if f.get("together") == "variables")
    names = {s["fn"] for s in part["now"]}
    assert {"TIMEOUT", "retries", "Limits.per_order"} <= names
    # the functions that use them stand beside them, edited or not
    assert {"attempts", "more_retries", "loosen", "Limits.allowed"} <= names
    assert shop["loose"] == []


CONF = """from dataclasses import dataclass


@dataclass
class Opts:
    depth: int = 3
    name: str = "x"


class Box:
    size = 4
    opts = Opts()

    def __init__(self, own: Opts | None = None):
        self.own = own or Opts()

    def deep(self):
        return self.opts.depth

    def own_name(self):
        return self.own.name


opts = Opts()
"""

USE = """from app import conf
from app.conf import Box, Opts, opts


def made_here():
    o = Opts()
    return o.depth


def typed_parameter(o: Opts):
    return o.depth


def imported_object():
    return opts.depth


def typed_box(b: Box):
    return b.size


def not_typed(o):
    return o.depth


def through_a_module(o):
    return conf.opts.name
"""


def test_a_field_read_through_an_object_the_code_types_is_a_use(project: Project) -> None:
    base = project.commit({"app/__init__.py": "", "app/conf.py": CONF, "app/use.py": USE})
    head = project.commit(
        {"app/conf.py": CONF.replace("= 3", "= 4").replace('"x"', '"y"').replace("= 4\n    o", "= 5\n    o")}
    )
    fns = _fns(compare(project, base, head), "app.conf")
    assert fns["Opts.depth"]["used_now"] == [
        "app.conf · Box.deep",
        "app.use · imported_object",
        "app.use · made_here",
        "app.use · typed_parameter",
    ]
    assert fns["Box.size"]["used_now"] == ["app.use · typed_box"]
    # an object nothing types, and a field reached through a module's object, are not followed
    assert fns["Opts.name"]["used_now"] == ["app.conf · Box.own_name"]


def test_every_changed_variable_is_in_one_part(shop: dict[str, Any]) -> None:
    drawn = {s["fn"] for f in shop["flows"] for s in [*f["before"], *f["now"]] if s.get("v")}
    assert drawn == {n for n, f in _fns(shop, "shop.settings").items() if f.get("var")}


def test_the_outline_says_which_steps_are_variables(shop: dict[str, Any]) -> None:
    lines = outline.render(shop).splitlines()
    assert "functions: 3 changed (1 new, 1 changed, 1 deleted), +8 -8 lines, 0 in no flow" in lines
    assert "variables: 7 changed (2 new, 3 changed, 2 deleted), their lines are counted above" in lines
    assert "    ~shop.settings:TAX_RATE  :5  +1 -1  var  was `TAX_RATE = 0.2`  now `TAX_RATE = 0.25`" in lines
    assert " +shop.settings:TIMEOUT  :8  +1 -0  var  now `TIMEOUT = 30`" in lines
