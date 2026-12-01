"""Key normalization for family role labels.

Family roles arrive in several spellings: the MAXQDA code ``S – Schwester``, the
legacy label ``Schwester``, and belege cells such as ``S  Schwester`` where the
en dash was lost. ``family_role_key`` folds these to one key, so they find the
same node. Mojibake such as ``Groeltern`` and genuinely different wordings such
as ``Großmutter mütterl.`` are not folded; the reviewed alias file lists them.
"""

from __future__ import annotations

import re
import unicodedata

# A MAXQDA code prefix: one to three capitals, then spaces or a dash, then the
# role name. It is matched before casefolding, so ``Vater v`` is not a prefix.
_CODE_PREFIX_RE = re.compile(r"^([A-ZÄÖÜ]{1,3})(?:\s+|\s*[\u2013\u2014-]\s*)(?=\S)")


def family_role_code(label: str) -> str | None:
    """Return the MAXQDA code prefix of a label, or None when it has none.

    >>> family_role_code("GE – Großeltern")
    'GE'
    >>> family_role_code("S  Schwester")
    'S'
    >>> family_role_code("Schwester") is None
    True
    """
    match = _CODE_PREFIX_RE.match(
        unicodedata.normalize("NFKC", str(label or "")).strip()
    )
    return match.group(1) if match else None


def family_role_key(value: str) -> str:
    """Normalize a family role label for matching.

    Case, punctuation, dashes, and spacing are folded, and a MAXQDA code prefix is
    dropped. A ``+`` is kept as the word ``plus``, so ``Vater (+)`` stays apart
    from ``Vater``.

    >>> family_role_key("S  Schwester") == family_role_key("S – Schwester")
    True
    >>> family_role_key("Ehepartner:in") == family_role_key("EP – Ehepartner*in")
    True
    >>> family_role_key("Vater (+)")
    'vater plus'
    """
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    text = _CODE_PREFIX_RE.sub("", text, count=1)
    text = text.replace("+", " plus ").casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())
