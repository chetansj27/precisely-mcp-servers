"""Seed data for encoded-field decode mappings.

Each entry maps an encoded field to a deterministic decode strategy.

Fields:
- type_name: GraphQL type containing the encoded field.
- field_name: Field name to decode.
- lookup_table: Optional logical lookup source/table name.
- lookup_key_column: Optional key column name in lookup source.
- lookup_value_column: Optional label/value column name in lookup source.
- mapping_json: Optional inline code->label map used at runtime.
- notes: Optional human-readable guidance.

Keep this list small and explicit. Runtime resolution reads from DB only.
"""

import re


def _to_snake(name: str) -> str:
    return re.sub(
        r"[^a-z0-9]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    ).strip("_")


def _lookup_mapping(type_name: str, field_name: str, notes: str) -> dict:
    field_snake = _to_snake(field_name)
    type_snake = _to_snake(type_name)
    return {
        "type_name": type_name,
        "field_name": field_name,
        "lookup_table": f"{type_snake}_{field_snake}_lookup",
        "lookup_key_column": "code",
        "lookup_value_column": "label",
        "mapping_json": {},
        "notes": notes,
    }


CATALOG_DECODE_MAPPINGS = [
    {
        "type_name": "ReplacementCost",
        "field_name": "replacementCostConfidenceCode",
        "lookup_table": "replacement_cost_confidence",
        "lookup_key_column": "code",
        "lookup_value_column": "label",
        "mapping_json": {
            "A": "High confidence",
            "B": "Medium confidence",
            "C": "Low confidence",
        },
        "notes": (
            "Bootstrap mapping for harness decode flow. "
            "Validate exact vendor semantics before production decisioning."
        ),
    },
    {
        "type_name": "PsyteGeodemographics",
        "field_name": "PSYTEGroupCode",
        "lookup_table": "psyte_group_lookup",
        "lookup_key_column": "group_code",
        "lookup_value_column": "group_label",
        "mapping_json": {},
        "notes": "Lookup-backed mapping expected; load authoritative codebook into lookup table.",
    },
    {
        "type_name": "PsyteGeodemographics",
        "field_name": "PSYTESegmentCode",
        "lookup_table": "psyte_segment_lookup",
        "lookup_key_column": "segment_code",
        "lookup_value_column": "segment_label",
        "mapping_json": {},
        "notes": "Lookup-backed mapping expected; load authoritative segment dictionary.",
    },
    {
        "type_name": "PropertyAttribute",
        "field_name": "standardizedLandUseCode",
        "lookup_table": "property_land_use_lookup",
        "lookup_key_column": "land_use_code",
        "lookup_value_column": "land_use_label",
        "mapping_json": {},
        "notes": "Lookup-backed mapping expected; placeholder for standardized land-use codebook.",
    },
    {
        "type_name": "Place",
        "field_name": "sic8",
        "lookup_table": "sic_8_lookup",
        "lookup_key_column": "sic8_code",
        "lookup_value_column": "sic8_description",
        "mapping_json": {},
        "notes": "Lookup-backed mapping expected; load official SIC code dictionary.",
    },
    _lookup_mapping(
        "PsyteGeodemographics",
        "PSYTECategoryCode",
        "Lookup-backed mapping expected; populate from official PSYTE category codebook.",
    ),
    _lookup_mapping(
        "Address",
        "propertyType",
        "Lookup-backed mapping expected; refer to address property type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "ownerType",
        "Lookup-backed mapping expected; refer to property owner type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "ownerVestingCode",
        "Lookup-backed mapping expected; refer to owner vesting key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "propertyVacancy",
        "Lookup-backed mapping expected; refer to vacancy indicator key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "propertyCategory",
        "Lookup-backed mapping expected; refer to property category key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "absenteeOwnerCode",
        "Lookup-backed mapping expected; refer to absentee owner key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingSquareFootageCode",
        "Lookup-backed mapping expected; refer to building area indicator key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingStyle",
        "Lookup-backed mapping expected; refer to building style key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingStories",
        "Lookup-backed mapping expected; refer to building stories key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingQuality",
        "Lookup-backed mapping expected; refer to building quality key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingType",
        "Lookup-backed mapping expected; refer to building type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingImprovementType",
        "Lookup-backed mapping expected; refer to improvement type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "mobileHome",
        "Lookup-backed mapping expected; refer to mobile home indicator key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingCondition",
        "Lookup-backed mapping expected; refer to building condition key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingConstruction",
        "Lookup-backed mapping expected; refer to construction key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "exteriorWalls",
        "Lookup-backed mapping expected; refer to exterior wall key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "roofFrameType",
        "Lookup-backed mapping expected; refer to roof frame key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "roofCover",
        "Lookup-backed mapping expected; refer to roof cover key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "roofShape",
        "Lookup-backed mapping expected; refer to roof shape key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "basementType",
        "Lookup-backed mapping expected; refer to basement type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "foundationType",
        "Lookup-backed mapping expected; refer to foundation type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "buildingClass",
        "Lookup-backed mapping expected; refer to building class key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "interiorWalls",
        "Lookup-backed mapping expected; refer to interior wall key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "floorType",
        "Lookup-backed mapping expected; refer to floor type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "otherRoomCodes",
        "Lookup-backed mapping expected; refer to room code key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "coolingType",
        "Lookup-backed mapping expected; refer to cooling type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "garageType",
        "Lookup-backed mapping expected; refer to garage type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "poolType",
        "Lookup-backed mapping expected; refer to pool type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "heatingType",
        "Lookup-backed mapping expected; refer to heating type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "energyType",
        "Lookup-backed mapping expected; refer to energy type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "fuelType",
        "Lookup-backed mapping expected; refer to fuel type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "assessmentDocumentType",
        "Lookup-backed mapping expected; refer to assessment document type key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "saleCode",
        "Lookup-backed mapping expected; refer to sale code key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "priorSaleDocumentCode",
        "Lookup-backed mapping expected; refer to prior sale document key.",
    ),
    _lookup_mapping(
        "PropertyAttribute",
        "taxExemptionCodes",
        "Lookup-backed mapping expected; refer to tax exemption key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "sellerIDCode",
        "Lookup-backed mapping expected; refer to seller ID code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "seller2IDCode",
        "Lookup-backed mapping expected; refer to secondary seller ID code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "buyerIDCode",
        "Lookup-backed mapping expected; refer to buyer ID code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "buyer2IDCode",
        "Lookup-backed mapping expected; refer to secondary buyer ID code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "buyerVestCode",
        "Lookup-backed mapping expected; refer to buyer vesting code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "propertyUseCode",
        "Lookup-backed mapping expected; refer to property use code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "deedDocumentTypeCode",
        "Lookup-backed mapping expected; refer to deed document type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "legalDescriptionCode",
        "Lookup-backed mapping expected; refer to legal description code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "deedTransactionType",
        "Lookup-backed mapping expected; refer to deed transaction code key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "lenderType",
        "Lookup-backed mapping expected; refer to lender type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "loanType",
        "Lookup-backed mapping expected; refer to loan type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "financingType",
        "Lookup-backed mapping expected; refer to financing type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "adjustableRateRider",
        "Lookup-backed mapping expected; refer to adjustable-rate rider key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "adjustableRateIndex",
        "Lookup-backed mapping expected; refer to adjustable-rate index key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "rateChangeFrequency",
        "Lookup-backed mapping expected; refer to rate-change frequency key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "prepaymentRider",
        "Lookup-backed mapping expected; refer to prepayment rider key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "interestRate",
        "Lookup-backed mapping expected; refer to interest rate type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "realEstateOwnedFlag",
        "Lookup-backed mapping expected; refer to REO flag key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "loanTransactionType",
        "Lookup-backed mapping expected; refer to loan transaction type key.",
    ),
    _lookup_mapping(
        "HistoricalSales",
        "salesPriceCode",
        "Lookup-backed mapping expected; refer to sales price code key.",
    ),
    _lookup_mapping(
        "Serviceability",
        "residentialBusinessIndicator",
        "Lookup-backed mapping expected; refer to residential/business indicator key.",
    ),
    _lookup_mapping(
        "Serviceability",
        "standardizedLandUseValues",
        "Lookup-backed mapping expected; refer to standardized land-use key.",
    ),
    _lookup_mapping(
        "Serviceability",
        "genealogy",
        "Lookup-backed mapping expected; refer to genealogy indicator key.",
    ),
    _lookup_mapping(
        "Serviceability",
        "buildingDesignation",
        "Lookup-backed mapping expected; refer to building designation key.",
    ),
    _lookup_mapping(
        "EarthRisk",
        "nehrpClassification",
        "Lookup-backed mapping expected; refer to NEHRP classification key.",
    ),
    _lookup_mapping(
        "EarthRisk",
        "nehrpCode",
        "Lookup-backed mapping expected; refer to NEHRP code key.",
    ),
]
