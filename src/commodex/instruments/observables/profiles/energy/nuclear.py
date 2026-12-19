from ..base import ObservableProfile, common, conditional

PROFILE = ObservableProfile(
    "nuclear", "energy",
    price=common("fuel_price"),
    flow=conditional("processing_rate"),
    quality=common("assay"),
    stock=common("fuel_stock"),
    capacity=common("enrichment_capacity"),
)
