from pathlib import Path

def test_valuation_section_rendered_once():
    source = Path("stock_app.py").read_text()
    # One import + one call site; the SEC valuation block must not duplicate.
    assert source.count("render_cached_valuation_research(") == 1
