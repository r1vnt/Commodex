"""Explicit year labels. Calendar applies the profile's operational boundaries."""

from ....core.calendar import tenors

YEAR_CODES = {
    "CAL": tenors.CalendarYear, "GY": tenors.GasYear, "WY": tenors.WaterYear,
    "CY": tenors.CropYear, "MY": tenors.MarketingYear, "FY": tenors.FinancialYear,
}
