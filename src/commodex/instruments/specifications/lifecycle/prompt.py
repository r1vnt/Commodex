"""Relative or absolute Calendar prompts, resolved at the caller's reference time."""

from dataclasses import dataclass

from ....core.calendar.prompts.resolution import resolve_prompt_code
from ..identifiers import _text


@dataclass(frozen=True, slots=True)
class PromptSpecification:
    code: str
    profile: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "code", _text(self.code, "code"))
        if self.profile is not None:
            object.__setattr__(self, "profile", _text(self.profile, "profile"))

    def resolve(self, **context):
        return resolve_prompt_code(self.code, profile=self.profile, **context)
