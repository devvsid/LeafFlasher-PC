"""Localization loader & runtime translator across 35 languages for Leaf Flasher PC."""

import json
import locale
import os
import sys
from typing import Dict, List, Optional


RTL_LANGS = {"ar", "fa", "ur"}


def _asset_locales_path() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    cand = os.path.join(base, "assets", "locales.json")
    if os.path.isfile(cand):
        return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "locales.json")


def _prefs_path() -> str:
    if os.name == "nt":
        root = os.environ.get("APPDATA", os.path.expanduser("~"))
        d = os.path.join(root, "LeafFlasher")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
        d = os.path.join(xdg, "LeafFlasher")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "prefs.json")


class _I18nManager:
    def __init__(self):
        self._languages: List[Dict[str, str]] = [{"code": "en", "name": "English", "native": "English"}]
        self._strings: Dict[str, Dict[str, str]] = {"en": {}}
        self._current: str = "en"
        self._load_bundle()
        self._load_saved_or_system()

    def _load_bundle(self):
        p = _asset_locales_path()
        if not os.path.isfile(p):
            return
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("languages"), list) and data["languages"]:
                self._languages = data["languages"]
            if isinstance(data.get("strings"), dict):
                self._strings = data["strings"]
        except Exception:
            pass

    def _valid_codes(self) -> set:
        return {item["code"] for item in self._languages}

    def _match_locale(self, raw: Optional[str]) -> str:
        if not raw:
            return "en"
        valid = self._valid_codes()
        norm = raw.split(".")[0].replace("_", "-")
        if norm in valid:
            return norm
        low = norm.lower()
        for c in valid:
            if c.lower() == low:
                return c
        if low.startswith("zh"):
            return "zh-TW" if any(k in low for k in ("tw", "hk", "mo", "hant")) else "zh-CN"
        if low.startswith("pt"):
            return "pt-PT" if low.startswith("pt-pt") else "pt-BR"
        if low.startswith("in"):
            return "id"
        short = low.split("-")[0]
        if short in valid:
            return short
        return "en"

    def _load_saved_or_system(self):
        p = _prefs_path()
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    prefs = json.load(f)
                saved = prefs.get("language")
                if saved and saved in self._valid_codes():
                    self._current = saved
                    return
            except Exception:
                pass
        try:
            sys_loc = locale.getlocale()[0] or locale.getdefaultlocale()[0]
        except Exception:
            sys_loc = None
        self._current = self._match_locale(sys_loc)

    def set_language(self, code: str) -> str:
        valid = self._valid_codes()
        chosen = code if code in valid else self._match_locale(code)
        self._current = chosen
        p = _prefs_path()
        prefs = {}
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    prefs = json.load(f) or {}
            except Exception:
                prefs = {}
        prefs["language"] = chosen
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(prefs, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return chosen

    def get_language(self) -> str:
        return self._current

    def get_language_meta(self, code: Optional[str] = None) -> Dict[str, str]:
        target = code or self._current
        for item in self._languages:
            if item["code"] == target:
                return item
        return self._languages[0]

    def list_languages(self) -> List[Dict[str, str]]:
        return list(self._languages)

    def is_rtl(self) -> bool:
        return self._current in RTL_LANGS

    def tr(self, key: str, fallback: Optional[str] = None, **kwargs) -> str:
        cur_map = self._strings.get(self._current, {})
        en_map = self._strings.get("en", {})
        txt = cur_map.get(key) or en_map.get(key) or (fallback if fallback is not None else key)
        if kwargs:
            try:
                txt = txt.format(**kwargs)
            except Exception:
                pass
        return txt


_I18N = _I18nManager()


def tr(key: str, fallback: Optional[str] = None, **kwargs) -> str:
    return _I18N.tr(key, fallback=fallback, **kwargs)


def set_language(code: str) -> str:
    return _I18N.set_language(code)


def get_language() -> str:
    return _I18N.get_language()


def get_language_meta(code: Optional[str] = None) -> Dict[str, str]:
    return _I18N.get_language_meta(code)


def list_languages() -> List[Dict[str, str]]:
    return _I18N.list_languages()


def is_rtl() -> bool:
    return _I18N.is_rtl()
