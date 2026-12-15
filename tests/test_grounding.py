from medextract.grounding import check_citation, normalize_for_matching, quote_on_page
from medextract.pdf import LoadedCase, LoadedPage


def _case():
    return LoadedCase(
        case_id="t",
        path="t.pdf",  # type: ignore[arg-type]
        pages=[
            LoadedPage(number=1, kind="text", text="Medication: Adalimumab (Humira) 40 mg subcutaneously every 2 weeks\nPlanned start date: 04/15/2025"),
            LoadedPage(number=2, kind="scanned", image_png=b"x"),
        ],
    )


def test_normalize_for_matching_ignores_case_punctuation_and_whitespace():
    assert normalize_for_matching("Dr. Elena Vasquez, MD") == normalize_for_matching("dr elena vasquez md")
    assert normalize_for_matching("01/10/2025") == "01 10 2025"
    assert normalize_for_matching("  A—B  ") == "a b"


def test_quote_found_across_line_wraps_and_punctuation():
    text = "Methotrexate\n15 mg oral\nonce weekly\n01/10/2025\nElena Vasquez, MD\nActive"
    assert quote_on_page("Methotrexate 15 mg oral once weekly 01/10/2025 Elena Vasquez MD Active", text)
    assert quote_on_page("Methotrexate, 15 mg oral, once weekly", text)


def test_quote_not_on_page():
    text = "Methotrexate 15 mg once weekly"
    assert not quote_on_page("Ibuprofen 600 mg every 8 hours", text)
    assert not quote_on_page("", text)
    assert not quote_on_page(None, text)


def test_check_citation_statuses():
    case = _case()
    assert check_citation("Adalimumab (Humira) 40 mg", 1, case) == "verified"
    assert check_citation("Ibuprofen 600 mg", 1, case) == "quote_not_found"
    assert check_citation("anything", 2, case) == "unverifiable_scanned"
    assert check_citation("anything", 9, case) == "page_out_of_range"
