# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.

# AxGram adaptation: use local Strings, omit debug logging and Android imports.
from __future__ import annotations
import re
from typing import Dict, Optional
from plugin_bundle import Strings

def _resolve_description(description: str, plugin_strings: Optional[Dict]) -> str:
    if not plugin_strings or '{' not in description:
        return description
    current_lang = Strings.get_current_language()
    lang_strings = plugin_strings.get(current_lang) or plugin_strings.get('en') or plugin_strings
    if not isinstance(lang_strings, dict):
        return description
    en_strings = plugin_strings.get('en') if isinstance(plugin_strings, dict) else None

    def replacer(m):
        key = m.group(1)
        val = lang_strings.get(key)
        if val is None and en_strings is not None:
            val = en_strings.get(key)
        if val is None:
            val = key
        return str(val)
    result = re.sub('\\{([^}]+)\\}', replacer, description)
    return result
