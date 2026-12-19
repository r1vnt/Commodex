from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "offsets", "environmental",
    price=common("offset_price"),
    quality=conditional("project_eligibility"),
    stock=common("credit_balance"),
)
