"""Resolve planner references into an independently verifiable evidence ledger."""
from pydantic import BaseModel, Field

from backend.domain.contracts import EvidenceRef, PageSnapshot


class EvidenceFact(BaseModel):
    fact_id: str
    observation_id: int
    source_type: str
    value: str
    claim: str = ""
    state: dict = Field(default_factory=dict)


class EvidenceResolution(BaseModel):
    facts: list[EvidenceFact] = Field(default_factory=list)
    invalid_references: list[str] = Field(default_factory=list)

    @property
    def all_valid(self) -> bool:
        """只有存在事实且没有非法引用时才视为完整有效。

        Returns:
            条件成立时返回 `True`，否则返回 `False`。
        """
        return bool(self.facts) and not self.invalid_references


class EvidenceLedger:
    """Lookup facts only from immutable observations, never from planner prose."""

    def __init__(self, observations: list[PageSnapshot]):
        """按观察编号建立不可变事实索引。

        Args:
            observations: 本次执行累积的页面观察。
        """
        self._observations = {item.observation_id: item for item in observations}

    def resolve(self, references: list[EvidenceRef]) -> EvidenceResolution:
        """逐条核验证据引用并转换为裁决器可见事实。

        Args:
            references: 行动 Agent 提交的证据引用。

        Returns:
            证据核验结果及解析出的页面事实。
        """
        facts: list[EvidenceFact] = []
        invalid: list[str] = []
        for index, reference in enumerate(references):
            snapshot = self._observations.get(reference.observation_id)
            prefix = f"evidence[{index}]"
            if snapshot is None:
                invalid.append(f"{prefix}: observation_not_found")
                continue
            if reference.source_type == "body":
                quote = reference.quote.strip()
                if not quote:
                    invalid.append(f"{prefix}: body_quote_required")
                    continue
                if quote not in snapshot.body_text:
                    invalid.append(f"{prefix}: body_quote_not_found")
                    continue
                facts.append(EvidenceFact(
                    fact_id=f"obs-{reference.observation_id}-body-{index}",
                    observation_id=reference.observation_id,
                    source_type="body",
                    value=quote,
                    claim=reference.claim,
                ))
                continue
            if reference.source_type == "url":
                value = snapshot.url
            elif reference.source_type == "title":
                value = snapshot.title
            elif reference.source_type == "element":
                element = next(
                    (item for item in snapshot.elements if item.index == reference.source_id),
                    None,
                )
                if element is None:
                    invalid.append(f"{prefix}: element_not_found")
                    continue
                value = element.text or element.accessible_name or element.placeholder
                facts.append(EvidenceFact(
                    fact_id=f"obs-{reference.observation_id}-element-{reference.source_id}",
                    observation_id=reference.observation_id,
                    source_type="element",
                    value=value,
                    claim=reference.claim,
                    state={
                        "checked": element.checked,
                        "enabled": element.enabled,
                        "visible": element.visible,
                        "options": element.options,
                    },
                ))
                continue
            else:  # Literal protects new data; this keeps old/corrupt rows safe.
                invalid.append(f"{prefix}: unsupported_source")
                continue
            facts.append(EvidenceFact(
                fact_id=f"obs-{reference.observation_id}-{reference.source_type}",
                observation_id=reference.observation_id,
                source_type=reference.source_type,
                value=value,
                claim=reference.claim,
            ))
        return EvidenceResolution(facts=facts, invalid_references=invalid)
