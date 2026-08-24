"""模型生成、面向界面展示的解释性文本契约。"""
from typing import Annotated

from pydantic import AfterValidator, Field


CHINESE_NARRATIVE_DESCRIPTION = (
    "面向用户展示的解释性文本；非空时必须使用简体中文叙述，"
    "可以在中文叙述中保留必要的英文页面原文、URL 和技术标识。"
)


def _contains_han_character(value: str) -> bool:
    """检查文本是否至少包含一个常用汉字或兼容汉字。"""
    return any(
        "\u3400" <= char <= "\u4dbf"
        or "\u4e00" <= char <= "\u9fff"
        or "\uf900" <= char <= "\ufaff"
        for char in value
    )


def _validate_chinese_narrative(value: str) -> str:
    """拒绝没有中文叙述的非空解释字段。"""
    if value.strip() and not _contains_han_character(value):
        raise ValueError(
            "解释性自由文本非空时必须使用简体中文；"
            "英文页面原文或技术标识需要放在中文叙述中"
        )
    return value


ChineseNarrative = Annotated[
    str,
    Field(description=CHINESE_NARRATIVE_DESCRIPTION),
    AfterValidator(_validate_chinese_narrative),
]
