"""Optional relationship-oriented communication knowledge, bundled locally.

The Markdown assets are the MIT-licensed goutoujunshi reference library copied
from the upstream Android project's app assets.  The selection approach mirrors
the original ReplyKnowledgeCatalog / ReplyKnowledgeSelector: send only a few
relevant sections (never the whole library) with each request.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Set

_ASSETS = Path(__file__).resolve().parent.parent / "assets" / "goutoujunshi"

_COMMON = [
    "SKILL.md",
    "references/practical/实战话术编排器：从一句回复到后续分支.md",
    "references/practical/巧妙接话技巧：让沟通更流畅的实用指南.md",
    "references/practical/回复口吻与自然感.md",
]

_SPECIFIC: Dict[str, List[str]] = {
    "crush": ["references/knowledge/06-吸引约会与关系启动.md"],
    "flirt": [
        "references/knowledge/06-吸引约会与关系启动.md",
        "references/practical/场景感、松弛感与社交校准：从接话到关系推进.md",
    ],
    "partner": [
        "references/knowledge/02-亲密关系心理学总论.md",
        "references/knowledge/07-沟通冲突与修复.md",
    ],
    "elder": [
        "references/knowledge/11-婚姻家庭与生命周期.md",
        "references/practical/高情商拒绝他人：体面护边界的实用指南.md",
    ],
    "younger_sibling": [
        "references/knowledge/11-婚姻家庭与生命周期.md",
        "references/practical/为他人提供情绪价值：温暖且有效的回应指南.md",
    ],
    "family": [
        "references/knowledge/12-金钱家务育儿与双方家庭.md",
        "references/knowledge/07-沟通冲突与修复.md",
    ],
    "friend": ["references/practical/为他人提供情绪价值：温暖且有效的回应指南.md"],
    "colleague": ["references/practical/提升表达逻辑性：从混乱到清晰的实用指南.md"],
}


@lru_cache(maxsize=16)
def load(relationship_id: str) -> str:
    paths = _COMMON + _SPECIFIC.get(relationship_id, [])
    parts = []
    for relative in paths:
        path = _ASSETS / relative
        if not path.is_file():
            continue
        parts.append("## 来源：" + relative + "\n" + path.read_text(encoding="utf-8-sig"))
    return "\n\n".join(parts)


def _keywords(sample: str) -> Set[str]:
    text = sample[-4000:]
    result: Set[str] = set()
    cjk: List[str] = []
    latin: List[str] = []
    stop = set("的了是我你他她它在和就都也很不没这那什么啊吧呢吗着过把被让给对说")

    def flush_cjk() -> None:
        value = "".join(cjk)
        for index in range(0, len(value) - 1):
            bigram = value[index:index + 2]
            if any(ch in stop for ch in bigram):
                continue
            result.add(bigram)
        cjk.clear()

    def flush_latin() -> None:
        if len(latin) >= 2:
            result.add("".join(latin))
        latin.clear()

    for char in text:
        code = ord(char)
        if 0x4E00 <= code <= 0x9FFF:
            flush_latin()
            cjk.append(char)
        elif code < 128 and char.isalnum():
            if cjk:
                flush_cjk()
            latin.append(char.lower())
        else:
            if cjk:
                flush_cjk()
            flush_latin()
    if cjk:
        flush_cjk()
    flush_latin()
    return result


def _sections(knowledge: str) -> List[str]:
    result: List[str] = []
    current: List[str] = []
    for line in knowledge.splitlines():
        if (line.startswith("## ") or line.startswith("### ")) and current:
            value = "\n".join(current).strip()
            if len(value) >= 120:
                result.append(value)
            current = []
        current.append(line)
    if current:
        value = "\n".join(current).strip()
        if len(value) >= 120:
            result.append(value)
    return result


def select(knowledge: str, sample: str, *, max_chars: int = 1600,
           max_sections: int = 2, min_score: int = 2) -> str:
    if len(knowledge) <= max_chars:
        return knowledge
    keywords = _keywords(sample)
    if not keywords:
        return ""
    scored = []
    for section in _sections(knowledge):
        score = sum(1 for keyword in keywords if keyword in section)
        if score >= min_score:
            scored.append((section, score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    picked = scored[:max_sections]
    if not picked:
        return ""
    output = ""
    budget = max_chars
    for section, _ in picked:
        if budget <= 120:
            break
        if output:
            if budget <= 122:
                break
            output += "\n\n"
            budget -= 2
        take = section[:max(0, budget)]
        output += take
        budget -= len(take)
    return output


def load_for(relationship_id: str, sample: str) -> str:
    return select(load(relationship_id), sample)
