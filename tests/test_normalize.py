from medextract.normalize import (
    canonical_name_key,
    normalize_dose,
    normalize_finding_fields,
    normalize_frequency,
    normalize_medication_name,
    normalize_prescriber,
    normalize_start_date,
)


def test_normalize_dose():
    assert normalize_dose("15 mg oral") == "15 mg"
    assert normalize_dose("15mg PO") == "15 mg"
    assert normalize_dose("500 MG") == "500 mg"
    assert normalize_dose("0.5 mg subcutaneous") == "0.5 mg"
    assert normalize_dose("20 units subcutaneous") == "20 units"
    assert normalize_dose("1000 mg oral") == "1000 mg"
    assert normalize_dose("1 mg") == "1 mg"
    assert normalize_dose(None) is None
    assert normalize_dose("") is None
    assert normalize_dose("not documented") is None
    assert normalize_dose("40 mg subcutaneously") == "40 mg"


def test_normalize_frequency_abbreviations():
    assert normalize_frequency("BID") == "twice daily"
    assert normalize_frequency("b.i.d.") == "twice daily"
    assert normalize_frequency("q.d.") == "once daily"
    assert normalize_frequency("QD") == "once daily"
    assert normalize_frequency("TID") == "three times daily"
    assert normalize_frequency("QID") == "four times daily"
    assert normalize_frequency("qHS") == "at bedtime"
    assert normalize_frequency("PRN") == "as needed"
    assert normalize_frequency("q8h") == "every 8 hours"
    assert normalize_frequency("q8h PRN") == "every 8 hours as needed"
    assert normalize_frequency("BID PRN") == "twice daily as needed"


def test_normalize_frequency_phrases_not_double_replaced():
    # Regression: bare "daily" must not be rewritten inside "twice daily".
    assert normalize_frequency("twice daily") == "twice daily"
    assert normalize_frequency("Twice a day") == "twice daily"
    assert normalize_frequency("once weekly") == "once weekly"
    assert normalize_frequency("weekly") == "once weekly"
    assert normalize_frequency("once monthly") == "once monthly"
    assert normalize_frequency("monthly") == "once monthly"
    assert normalize_frequency("every 2 weeks") == "every 2 weeks"
    assert normalize_frequency("every two weeks") == "every 2 weeks"
    assert normalize_frequency("once daily at bedtime") == "once daily at bedtime"
    assert normalize_frequency("at bedtime") == "at bedtime"
    assert normalize_frequency("every 8 hours as needed") == "every 8 hours as needed"
    assert normalize_frequency("as needed") == "as needed"
    # Unknown phrasing is preserved rather than dropped.
    assert normalize_frequency("with meals") == "with meals"
    assert normalize_frequency(None) is None


def test_normalize_start_date_formats():
    assert normalize_start_date("03/14/2025") == ("2025-03-14", "day")
    assert normalize_start_date("3/4/25") == ("2025-03-04", "day")
    assert normalize_start_date("2025-04-15") == ("2025-04-15", "day")
    assert normalize_start_date("March 4, 2025") == ("2025-03-04", "day")
    assert normalize_start_date("4 Mar 2025") == ("2025-03-04", "day")
    assert normalize_start_date("07/2023") == ("2023-07", "month")
    assert normalize_start_date("July 2023") == ("2023-07", "month")
    assert normalize_start_date("Jul 2023") == ("2023-07", "month")
    assert normalize_start_date("2019") == ("2019", "year")
    assert normalize_start_date("started 01/10/2025") == ("2025-01-10", "day")
    assert normalize_start_date("on 2025-04-20") == ("2025-04-20", "day")


def test_normalize_start_date_unknown_or_invalid():
    for value in (None, "", "Not documented", "unknown", "n/a"):
        assert normalize_start_date(value) == (None, None)
    # Invalid calendar date is not silently converted.
    iso, precision = normalize_start_date("02/30/2025")
    assert iso == "02/30/2025" and precision == "unknown"


def test_normalize_prescriber():
    assert normalize_prescriber("Dr. Elena Vasquez, MD") == "Elena Vasquez"
    assert normalize_prescriber("Elena Vasquez, MD") == "Elena Vasquez"
    assert normalize_prescriber("Marcus Okafor MD") == "Marcus Okafor"
    assert normalize_prescriber("Priya Raman, M.D.") == "Priya Raman"
    assert normalize_prescriber("Jordan Ellis, FNP-C") == "Jordan Ellis"
    assert normalize_prescriber("Prescriber: Samuel Ortiz, MD") == "Samuel Ortiz"
    assert normalize_prescriber("not documented") is None
    assert normalize_prescriber(None) is None


def test_normalize_medication_name():
    assert normalize_medication_name("Adalimumab (Humira)") == "Adalimumab"
    assert normalize_medication_name("METFORMIN") == "Metformin"
    assert normalize_medication_name("metformin") == "Metformin"
    assert normalize_medication_name("metformin HCl") == "Metformin"
    assert normalize_medication_name("Insulin glargine") == "Insulin glargine"
    assert normalize_medication_name("  ") is None
    assert canonical_name_key("Adalimumab (Humira)") == "adalimumab"
    assert canonical_name_key("metformin HCl") == "metformin"


def test_normalize_finding_fields_records_notes():
    fields, notes = normalize_finding_fields(
        medication="adalimumab (Humira)",
        name_as_written="Adalimumab (Humira)",
        dose="40 mg subcutaneous",
        frequency="Q2W",
        start_date="04/15/2025",
        prescriber="Dr. Elena Vasquez, MD",
    )
    assert fields["medication"] == "Adalimumab"
    assert fields["dose"] == "40 mg"
    assert fields["frequency"] == "every 2 weeks"
    assert fields["start_date"] == "2025-04-15"
    assert fields["start_date_precision"] == "day"
    assert fields["prescriber"] == "Elena Vasquez"
    assert any("dose normalised" in n for n in notes)
    assert any("prescriber normalised" in n for n in notes)
