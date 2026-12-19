from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "critical_minerals", "metals",
    price=common("mineral_price"),
    flow=conditional("extraction_rate"),
    quality=common("contaminant_content"),
    stock=common("stockpile"),
    weather=conditional("rainfall"),
    capacity=conditional("refining_capacity"),
)
