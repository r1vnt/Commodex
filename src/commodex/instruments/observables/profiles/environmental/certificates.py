from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "certificates", "environmental",
    price=common("certificate_price"),
    flow=conditional("generation"),
    quality=conditional("certificate_eligibility"),
    stock=common("certificate_balance"),
    weather=conditional("irradiance"),
)
