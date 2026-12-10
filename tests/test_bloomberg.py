"""Bloomberg loaders, tested on small hand-made workbooks laid out exactly as a refreshed template (there is no
Terminal here: cells hold the values the BDP/BDH formulas would have returned)."""
import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook

from smartmoney import config
from smartmoney.sources import bloomberg_news as bn
from smartmoney.sources import bloomberg_prices as bp


def _price_book(path, delist_early=False):
    wb = Workbook()
    wb.active.title = "Instructions"
    tk = wb.create_sheet("Tickers")
    tk.append(["row", "issuer_cik", "issuer_name", "last_symbol", "cusip", "lookup", "bbg_id", "bbg_name", "first_event", "n_events"])
    tk.append([1, 111, "ACME WIDGETS INC", "ACME", "000000AA1", "/cusip/000000AA1", "BBG000AAAAA1", "Acme Widgets Inc", "2015-03-02", 1])
    tk.append([2, 222, "BETA CORP", "BETA", None, "BETA US Equity", "BBG000BBBBB2", "Zeta Mining Ltd", "2015-03-02", 1])  # wrong company
    tk.append([3, 333, "GAMMA INC", "GAM", None, "GAM US Equity", "#N/A Invalid Security", "#N/A Invalid Security", "2015-03-02", 1])
    ds = wb.create_sheet("Data")
    days = pd.bdate_range("2015-01-26", "2015-06-10")
    if delist_early:
        days = days[days <= "2015-04-15"]
    for k, cik in enumerate((111, 222, 333)):
        c = k * bp.BLOCK + 1
        ds.cell(1, c, "issuer_cik"), ds.cell(1, c + 1, cik)
        ds.cell(2, c, "start"), ds.cell(2, c + 1, "2015-01-26")
        ds.cell(3, c, "end"), ds.cell(3, c + 1, "2015-06-10")
        if cik == 333:
            ds.cell(4, c, "#N/A Invalid Security")
            continue
        for i, d in enumerate(days):
            ds.cell(4 + i, c, d.to_pydatetime()), ds.cell(4 + i, c + 1, 100 * 1.001 ** i)
            ds.cell(4 + i, c + 2, 10.0 + i * 0.01), ds.cell(4 + i, c + 3, 50_000)
    sp = wb.create_sheet("SPY")
    sp.cell(1, 1, "issuer_cik"), sp.cell(1, 2, "SPY"), sp.cell(2, 1, "start"), sp.cell(3, 1, "end")
    for i, d in enumerate(pd.bdate_range("2015-01-26", "2015-06-10")):
        sp.cell(4 + i, 1, d.to_pydatetime()), sp.cell(4 + i, 2, 200 + i), sp.cell(4 + i, 3, 200 + i), sp.cell(4 + i, 4, 1)
    wb.save(path)


@pytest.fixture
def bbg(tmp_path, monkeypatch):
    from smartmoney.sources import prices
    monkeypatch.setattr(bp, "DIR", tmp_path / "prices_in")
    monkeypatch.setattr(bp, "WINDOWS_PATH", tmp_path / "windows.parquet")
    monkeypatch.setattr(prices, "PRICE_DIR", tmp_path / "px")
    monkeypatch.setattr(config, "BLOOMBERG", "auto")
    (tmp_path / "prices_in").mkdir()
    return tmp_path


def test_read_workbook_name_check_and_blocks(tmp_path):
    _price_book(tmp_path / "b.xlsx")
    tk, data, spy = bp.read_workbook(tmp_path / "b.xlsx")
    assert tk.set_index("issuer_cik").name_ok.to_dict() == {111: True, 222: False, 333: False}
    assert set(data) == {111, 222} and len(data[111]) == len(pd.bdate_range("2015-01-26", "2015-06-10"))
    assert spy is not None and len(spy) > 50


def test_ingest_writes_price_files_only_for_verified_issuers(bbg):
    from smartmoney.research import returns as R
    from smartmoney.sources import prices
    _price_book(bbg / "prices_in" / "ftsm_prices_001.xlsx")
    t = bp.ingest()
    assert t.set_index("issuer_cik").used.to_dict() == {111: True, 222: False, 333: False}
    assert prices.path("BBG-111").exists() and not prices.path("BBG-222").exists()
    s = R.Series.load("BBG-111")
    assert s is not None and np.isclose(s.adj[1] / s.adj[0], 1.001)  # total-return index drives returns


def test_off_switch_ignores_files(bbg, monkeypatch):
    _price_book(bbg / "prices_in" / "ftsm_prices_001.xlsx")
    monkeypatch.setattr(config, "BLOOMBERG", "off")
    assert not bp.available() and bp.ingest().empty


def test_reconciliation_and_window_masking(bbg):
    _price_book(bbg / "prices_in" / "ftsm_prices_001.xlsx")
    bp.ingest()
    rec = pd.DataFrame({"issuer_cik": [111, 444], "yahoo_symbol": [None, "XYZ"], "usable": [False, True],
                        "symbol_method": ["none", "sec_current"]})
    r = bp.apply_to_reconciliation(rec)
    assert r.yahoo_symbol.tolist() == ["BBG-111", "XYZ"] and r.usable.tolist() == [True, True]
    ev = pd.DataFrame({"issuer_cik": [111], "yahoo_symbol": ["BBG-111"], "entry_date": [pd.Timestamp("2015-03-03")],
                       "ret_60": [0.05], "exc_60": [0.01], "ret_90": [0.07], "exc_90": [0.02], "beta": [1.1]})
    m = bp.mask_windows(ev, horizons=(60, 90))
    assert m.ret_60.notna().all()          # 60 trading days after Mar 3 is inside the window (ends Jun 10)
    assert m.ret_90.isna().all() and m.exc_90.isna().all()  # would read past the window: voided, not guessed
    assert m.beta.isna().all()             # look-backs longer than the window are voided


def test_delisting_inside_window_keeps_hold_to_last(bbg):
    _price_book(bbg / "prices_in" / "ftsm_prices_001.xlsx", delist_early=True)
    bp.ingest()
    w = pd.read_parquet(bp.WINDOWS_PATH)
    assert w.set_index("issuer_cik").ended_inside.loc[111]  # data stopped in April: a real delisting
    ev = pd.DataFrame({"issuer_cik": [111], "yahoo_symbol": ["BBG-111"], "entry_date": [pd.Timestamp("2015-03-03")],
                       "ret_60": [-0.4], "exc_60": [-0.45]})
    assert bp.mask_windows(ev, horizons=(60,)).ret_60.notna().all()


def test_news_loader_public_next_day(tmp_path, monkeypatch):
    monkeypatch.setattr(bn, "DIR", tmp_path)
    monkeypatch.setattr(bn, "DAILY_PATH", tmp_path / "news.parquet")
    monkeypatch.setattr(config, "BLOOMBERG", "auto")
    wb = Workbook()
    wb.active.title = "Instructions"
    tk = wb.create_sheet("Tickers")
    tk.append(["row", "symbol", "name", "lookup", "bbg_id", "bbg_name"])
    tk.append([1, "AAPL", "Apple Inc", "AAPL US Equity", "BBG000B9XRY4", "Apple Inc"])
    tk.append([2, "OLD", "Old Co", "OLD US Equity", "#N/A Invalid Security", "#N/A"])
    ds = wb.create_sheet("Data")
    width = len(bn.FIELDS) + 1
    for k, sym in enumerate(("AAPL", "OLD")):
        c = k * width + 1
        ds.cell(1, c, "issuer_cik"), ds.cell(1, c + 1, sym), ds.cell(2, c, "start"), ds.cell(3, c, "end")
        for i, d in enumerate(pd.date_range("2020-01-01", periods=5)):
            ds.cell(4 + i, c, d.to_pydatetime())
            for j, v in enumerate((0.2, 3, 1, 6)):
                ds.cell(4 + i, c + 1 + j, v)
    wb.create_sheet("Meta").append(["fields"] + bn.FIELDS)
    wb.save(tmp_path / "ftsm_news_001.xlsx")
    d = bn.ingest()
    assert set(d.yahoo_symbol) == {"AAPL"}  # unresolved identifiers are dropped
    assert (d.stories == 10).all() and (d.sentiment == 0.2).all()
    assert ((d.public_date - d.date) == pd.Timedelta(days=1)).all()  # day d is public only on d+1
