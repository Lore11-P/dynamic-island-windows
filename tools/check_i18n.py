"""Self-check for the Italian/English translation table and helpers."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dynamic_island import i18n  # noqa: E402

SOURCES = (
    "dynamic_island/ui/island.py",
    "dynamic_island/providers/hub.py",
    "dynamic_island/providers/weather.py",
    "dynamic_island/providers/quotas.py",
    "dynamic_island/providers/calendar.py",
    "dynamic_island/ui/approvals.py",
    "dynamic_island/ui/wheel.py",
    "dynamic_island/ui/settings.py",
    "dynamic_island/app.py",
)

# Words that are intentionally identical in Italian and English.
SAME_IN_EN = {"Download", "Steam", "OpenCode", "Bluetooth", "Timer", "Volume HUD"}

# tray strings wrapped in app.py by the settings batch
TRAY_KEYS = (
    "Mostra / Nascondi", "Espandi / Comprimi", "Mappa del lavoro",
    "Modalit\u00e0 concentrazione", "Nascondi a schermo intero", "Nascondi dopo",
    "30 secondi", "1 minuto", "2 minuti", "5 minuti", "Mai",
    "Avvia all'accensione", "Sposta sul monitor attivo", "Aggiungi file\u2026",
    "Svuota file", "Prova notifica", "Estensione Chrome\u2026",
    "Temperatura CPU\u2026", "Esci", "Impostazioni\u2026",
)


def check_table() -> None:
    assert i18n.EN, "empty translation table"
    for key, value in i18n.EN.items():
        assert isinstance(key, str) and key.strip(), f"bad key: {key!r}"
        assert isinstance(value, str) and value.strip(), f"empty translation: {key!r}"
    assert len(i18n.MONTHS_IT) == len(i18n.MONTHS_EN) == 12
    assert len(i18n.DAYS_IT) == len(i18n.DAYS_EN) == 7
    assert len(i18n.WEEK_IT) == len(i18n.WEEK_EN) == 7
    assert i18n.MONTHS_EN[0] == "January"
    assert i18n.DAYS_EN[0] == "Monday"


def check_italian() -> None:
    i18n.set_language("it")
    assert i18n.language() == "it"
    assert i18n.t("Sistema") == "Sistema"
    for key in i18n.EN:
        assert i18n.t(key) == key, f"italian changed: {key!r}"
    assert i18n.month_name(0) == "gennaio"
    assert i18n.month_name(0, capitalize=True) == "Gennaio"
    assert i18n.day_name(0) == "luned\u00ec"
    assert i18n.week_letters() == ("L", "M", "M", "G", "V", "S", "D")


def check_english() -> None:
    i18n.set_language("en")
    assert i18n.language() == "en"
    assert i18n.t("Sistema") == "System"
    assert i18n.t("testo non in tabella") == "testo non in tabella"
    assert i18n.month_name(0) == "January"
    assert i18n.month_name(10, capitalize=True) == "November"
    assert i18n.day_name(0) == "Monday"
    assert i18n.week_letters() == ("M", "T", "W", "T", "F", "S", "S")
    assert f"{i18n.day_name(0)} 30 {i18n.month_name(10)}" == "Monday 30 November"
    assert f"{i18n.month_name(10, capitalize=True)} 2026" == "November 2026"
    for key in (
        "Parz. nuvoloso", "Pioggia", "Download completato", "in pausa",
        "scegli formato", "Documento", "Svuota file",
        "piano {plan}", "contesto", "token oggi", "token sessione",
        "token di contesto", "usati", "Senza titolo", "Calendario",
        "Calendario non disponibile", "In corso", "server non attivo",
    ) + TRAY_KEYS:
        assert i18n.t(key) != key, f"missing translation: {key!r}"


def check_fallback() -> None:
    i18n.set_language("de")
    assert i18n.language() == "it"
    assert i18n.t("Sistema") == "Sistema"
    i18n.init_from_config({"language": "en"})
    assert i18n.language() == "en"
    i18n.init_from_config({})
    assert i18n.language() == "it"


def check_wrapped_literals() -> None:
    """Every constant passed to t() in this batch must exist in EN."""
    for name in SOURCES:
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "t" and node.args):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    assert arg.value in i18n.EN, f"missing EN for {arg.value!r} in {name}"


def _t_constants(name: str) -> set[str]:
    tree = ast.parse((ROOT / name).read_text(encoding="utf-8-sig"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "t"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.add(arg.value)
    return found


def check_plural_units() -> None:
    i18n.set_language("en")
    assert f"1 {i18n.t('file')}" == "1 file"
    assert f"3 {i18n.t('files')}" == "3 files"
    assert i18n.t("Attivo da") == "Active for"
    assert i18n.t("g") == "d"


def check_surfaces() -> None:
    """Settings and tray surfaces added by this batch are translated."""
    from dynamic_island import app as app_module  # noqa: E402  (import only)
    from dynamic_island.ui import settings  # noqa: E402  (class definitions only)

    i18n.set_language("en")
    assert callable(app_module.t), "app.py uses t() without importing it"
    for key in ("Impostazioni", "Aspetto", "Pannello", "Comportamento",
                "Contenuti", "Avvio", "Tema", "Lingua", "Salva", "Annulla",
                "prossimamente", "Disponibile in un prossimo aggiornamento"):
        assert i18n.t(key) != key, f"missing settings translation: {key!r}"
    for key in ("Notte", "Chiaro", "Vetro"):
        assert i18n.t(key) != key, f"missing theme name: {key!r}"
    for _key, label in settings.PANEL_ITEMS:
        assert i18n.t(label) != label or label in SAME_IN_EN, \
            f"missing panel translation: {label!r}"
    assert "cursore in alto al centro per mostrarla" in \
        _t_constants("dynamic_island/app.py")


def check_island_import() -> None:
    from dynamic_island.ui import island  # noqa: E402  (import only, no QApplication)

    assert island.MONTHS_IT == i18n.MONTHS_IT
    assert island.DAYS_IT == i18n.DAYS_IT
    assert island.WEEK_IT == i18n.WEEK_IT


def main() -> int:
    try:
        check_table()
        check_italian()
        check_english()
        check_fallback()
        check_wrapped_literals()
        check_plural_units()
        check_surfaces()
        check_island_import()
        print(f"i18n check ok: {len(i18n.EN)} translations")
        return 0
    finally:
        i18n.set_language("it")


if __name__ == "__main__":
    raise SystemExit(main())
