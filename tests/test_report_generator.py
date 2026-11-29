"""Tests for the HTML validation report."""

from converter.report_generator import generate_link_validation_report


def test_report_keeps_css_and_renders_counts(tmp_path):
    report = generate_link_validation_report(
        ["a.html -> Link '/x/' has no index.html"],
        ["xyz"],
        ["b.html (OSError)"],
        tmp_path,
    )

    assert report == tmp_path / "conversion_report.html"
    text = report.read_text(encoding="utf-8")
    assert "font-family: Arial" in text
    assert "Missing Index Pages (1)" in text
    assert "<code>.xyz</code>" in text
    assert "b.html (OSError)" in text
    assert "{missing_links_count}" not in text


def test_empty_issue_lists_render_zero_counts_and_no_sections(tmp_path):
    report = generate_link_validation_report([], [], [], tmp_path)

    assert report is not None
    text = report.read_text(encoding="utf-8")
    assert text.count('<div class="stat-number">0</div>') == 3
    assert '<div class="issue-item' not in text
    assert "Missing Index Pages (1)" not in text


def test_unknown_extensions_are_deduplicated_and_sorted(tmp_path):
    report = generate_link_validation_report([], ["zzz", "aaa", "zzz"], [], tmp_path)

    assert report is not None
    text = report.read_text(encoding="utf-8")
    assert "Unknown MIME Types (2)" in text
    assert text.count("<code>.aaa</code>") == 1
    assert text.count("<code>.zzz</code>") == 1
    assert text.index("<code>.aaa</code>") < text.index("<code>.zzz</code>")


def test_write_failure_is_logged_and_returns_none(tmp_path, caplog):
    not_a_directory = tmp_path / "occupied"
    not_a_directory.write_text("x", encoding="utf-8")

    report = generate_link_validation_report([], [], [], not_a_directory)

    assert report is None
    assert "Failed to generate report" in caplog.text
