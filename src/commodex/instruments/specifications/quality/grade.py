"""Grade identity is a namespace, a stable code and an opaque version."""

from dataclasses import dataclass
from datetime import date

from ....core.conventions import EffectivePeriod
from .._common import _members
from ..identifiers import CommodityId, GradeId, SpecificationVersion, _text
from .attributes import QualityAttributeSpec
from .limits import QualityConstraint


@dataclass(frozen=True, slots=True, order=True)
class GradeReference:
    grade_id: GradeId
    version: SpecificationVersion
    namespace: str = "local"

    def __post_init__(self):
        name = _text(self.namespace, "namespace")
        code = GradeId(self.grade_id)
        if ":" in code:
            prefix, code = code.split(":", 1)
            if name != "local" and prefix != name:
                raise ValueError("Conflicting grade namespaces")
            name = _text(prefix, "namespace")
            code = GradeId(code)
        if ":" in name or ":" in code:
            raise ValueError("Expected namespace:grade_id")
        object.__setattr__(self, "namespace", name)
        object.__setattr__(self, "grade_id", code)
        object.__setattr__(self, "version", SpecificationVersion(self.version))

    @property
    def qualified_id(self):
        return GradeId(f"{self.namespace}:{self.grade_id}")


@dataclass(frozen=True, slots=True)
class CommodityGrade:
    grade_id: GradeId
    commodity_id: CommodityId
    name: str
    attributes: tuple[QualityAttributeSpec, ...]
    origin_id: str | None = None
    standard_id: str | None = None
    certification_ids: tuple[str, ...] = ()
    effective_from: date | None = None
    effective_to: date | None = None
    namespace: str = "local"
    version: SpecificationVersion = SpecificationVersion("1")
    constraints: tuple[QualityConstraint, ...] = ()

    def __post_init__(self):
        ref = self.reference
        for key in ("grade_id", "namespace", "version"):
            object.__setattr__(self, key, getattr(ref, key))
        object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        object.__setattr__(self, "name", _text(self.name, "name"))
        for key in ("origin_id", "standard_id"):
            if getattr(self, key) is not None:
                object.__setattr__(self, key, _text(getattr(self, key), key))
        ids = _members(self.certification_ids, lambda v: _text(v, "certification_id"))
        object.__setattr__(self, "certification_ids", ids)
        attrs = tuple(self.attributes)
        if not all(isinstance(a, QualityAttributeSpec) for a in attrs):
            raise TypeError("Expected QualityAttributeSpec records")
        if not attrs and not ids and self.origin_id is None:
            raise ValueError("A grade requires at least one verifiable requirement")
        names = {a.attribute_id for a in attrs}
        if len(names) != len(attrs):
            raise ValueError("Duplicate quality attribute")
        object.__setattr__(self, "attributes", attrs)
        constraints = tuple(self.constraints)
        for constraint in constraints:
            if not isinstance(constraint, QualityConstraint):
                raise TypeError("Expected QualityConstraint")
            if not set(constraint.attribute_ids) <= names or (
                constraint.when_attribute is not None and constraint.when_attribute not in names
            ):
                raise ValueError("Unknown constraint attribute")
        object.__setattr__(self, "constraints", constraints)
        EffectivePeriod(self.effective_from, self.effective_to)

    @property
    def reference(self):
        return GradeReference(self.grade_id, self.version, self.namespace)

    @property
    def effective_period(self):
        return EffectivePeriod(self.effective_from, self.effective_to)

    def validate(self, measurements, **options):
        from .eligibility import validate_grade

        return validate_grade(self, measurements, **options)
