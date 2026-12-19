from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "carbon", "environmental",
    price=common("allowance_price"),
    quality=conditional("scheme_eligibility"),
    stock=common("registry_balance"),
)
