from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "gemstones", "other",
    price=common("stone_price"),
    quality=common("clarity"),
    stock=common("vault_stock"),
    capacity=conditional("cutting_capacity"),
)
