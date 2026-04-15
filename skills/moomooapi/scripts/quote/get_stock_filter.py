#!/usr/bin/env python3
"""
Stock Screener

Function: Screen stocks based on conditions such as price, market cap, PE, change rate, etc.
Usage: python get_stock_filter.py --market HK --min-price 10 --max-price 100

API Limits:
- Not supported under HK stock BMP permission
- Max 10 requests per 30 seconds
- Max 200 results per page

Parameter Notes:
- market: Does not distinguish between SH and SZ; passing either returns stocks from both markets
- filter_list: Element types can be SimpleFilter / AccumulateFilter / FinancialFilter / CustomIndicatorFilter / PatternFilter
- filter_min/filter_max: Closed interval; defaults to -infinity / +infinity if not specified
- is_no_filter: True means no filtering, False means apply filter; defaults to no filtering if not specified
- sort: Defaults to no sorting if not specified

Return Field Notes:
- turnover_rate/change_rate/amplitude: Percentage fields, 20 corresponds to 20%
- total_share/float_share: Unit: shares
- float_market_val: Unit: currency unit (e.g. HKD/USD/CNY)
"""
import argparse
import json
import sys
import os as _os
sys.path.insert(0, _os.path.normpath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..")))
from common import (
    create_quote_context,
    check_ret,
    safe_close,
    is_empty,
    safe_get,
    safe_float,
    safe_int,
    df_to_records,
    Market,
    SimpleFilter,
    AccumulateFilter,
    FinancialFilter,
    FinancialQuarter,
    StockField,
    SortDir,
)

MARKET_MAP = {
    "HK": Market.HK,
    "US": Market.US,
    "SH": Market.SH,
    "SZ": Market.SZ,
}

SORT_MAP = {
    "market_val": StockField.MARKET_VAL,
    "price": StockField.CUR_PRICE,
    "volume": StockField.VOLUME,
    "turnover": StockField.TURNOVER,
    "turnover_rate": StockField.TURNOVER_RATE,
    "change_rate": StockField.CHANGE_RATE,
    "pe": StockField.PE_TTM,
    "pb": StockField.PB_RATE,
}

QUARTER_MAP = {
    "ANNUAL": FinancialQuarter.ANNUAL,
    "FIRST_QUARTER": FinancialQuarter.FIRST_QUARTER,
    "INTERIM": FinancialQuarter.INTERIM,
    "THIRD_QUARTER": FinancialQuarter.THIRD_QUARTER,
}


def get_stock_filter(market="HK", limit=20, sort=None, asc=False, output_json=False, **kwargs):
    market_enum = MARKET_MAP.get(market.upper(), Market.HK)
    filter_list = []

    # SimpleFilter: price, market cap, PE, PB
    simple = SimpleFilter()
    has_simple = False
    if kwargs.get("min_price") is not None:
        simple.filter_min = kwargs["min_price"]
        simple.stock_field = StockField.CUR_PRICE
        has_simple = True
    if kwargs.get("max_price") is not None:
        simple.filter_max = kwargs["max_price"]
        simple.stock_field = StockField.CUR_PRICE
        has_simple = True
    if has_simple:
        filter_list.append(simple)

    if kwargs.get("min_market_cap") is not None or kwargs.get("max_market_cap") is not None:
        sf = SimpleFilter()
        sf.stock_field = StockField.MARKET_VAL
        if kwargs.get("min_market_cap") is not None:
            sf.filter_min = kwargs["min_market_cap"] * 1e8
        if kwargs.get("max_market_cap") is not None:
            sf.filter_max = kwargs["max_market_cap"] * 1e8
        filter_list.append(sf)

    if kwargs.get("min_pe") is not None or kwargs.get("max_pe") is not None:
        sf = SimpleFilter()
        sf.stock_field = StockField.PE_TTM
        if kwargs.get("min_pe") is not None:
            sf.filter_min = kwargs["min_pe"]
        if kwargs.get("max_pe") is not None:
            sf.filter_max = kwargs["max_pe"]
        filter_list.append(sf)

    if kwargs.get("min_pb") is not None or kwargs.get("max_pb") is not None:
        sf = SimpleFilter()
        sf.stock_field = StockField.PB_RATE
        if kwargs.get("min_pb") is not None:
            sf.filter_min = kwargs["min_pb"]
        if kwargs.get("max_pb") is not None:
            sf.filter_max = kwargs["max_pb"]
        filter_list.append(sf)

    # AccumulateFilter: change rate, volume, turnover rate
    if kwargs.get("min_change_rate") is not None or kwargs.get("max_change_rate") is not None:
        af = AccumulateFilter()
        af.stock_field = StockField.CHANGE_RATE
        if kwargs.get("min_change_rate") is not None:
            af.filter_min = kwargs["min_change_rate"]
        if kwargs.get("max_change_rate") is not None:
            af.filter_max = kwargs["max_change_rate"]
        filter_list.append(af)

    if kwargs.get("min_volume") is not None:
        af = AccumulateFilter()
        af.stock_field = StockField.VOLUME
        af.filter_min = kwargs["min_volume"]
        filter_list.append(af)

    if kwargs.get("min_turnover_rate") is not None or kwargs.get("max_turnover_rate") is not None:
        af = AccumulateFilter()
        af.stock_field = StockField.TURNOVER_RATE
        if kwargs.get("min_turnover_rate") is not None:
            af.filter_min = kwargs["min_turnover_rate"]
        if kwargs.get("max_turnover_rate") is not None:
            af.filter_max = kwargs["max_turnover_rate"]
        filter_list.append(af)

    # Sorting
    accumulate_fields = {"volume", "turnover", "turnover_rate", "change_rate"}
    if sort and sort in SORT_MAP:
        if sort in accumulate_fields:
            sf_sort = AccumulateFilter()
        else:
            sf_sort = SimpleFilter()
        sf_sort.stock_field = SORT_MAP[sort]
        sf_sort.is_no_filter = True
        sf_sort.sort = SortDir.ASCEND if asc else SortDir.DESCEND
        filter_list.append(sf_sort)

    if not filter_list:
        sf_default = SimpleFilter()
        sf_default.stock_field = StockField.MARKET_VAL
        sf_default.is_no_filter = True
        sf_default.sort = SortDir.DESCEND
        filter_list.append(sf_default)

    ctx = None
    try:
        ctx = create_quote_context()
        ret, data = ctx.get_stock_filter(market_enum, filter_list, begin=0, num=limit)
        check_ret(ret, data, ctx, "stock screener")

        last_page, all_count, stock_list = data

        if not stock_list:
            if output_json:
                print(json.dumps({"data": []}))
            else:
                print("No data")
            return

        records = []
        for item in stock_list:
            records.append({
                "code": getattr(item, "stock_code", ""),
                "name": getattr(item, "stock_name", ""),
                "price": safe_float(getattr(item, "cur_price", 0)),
                "change_rate": safe_float(getattr(item, "change_rate", 0)),
                "market_val": safe_float(getattr(item, "market_val", 0)),
                "volume": safe_int(getattr(item, "volume", 0)),
                "pe": safe_float(getattr(item, "pe_ttm", 0)),
                "pb": safe_float(getattr(item, "pb_rate", 0)),
                "turnover_rate": safe_float(getattr(item, "turnover_rate", 0)),
            })

        if output_json:
            print(json.dumps({"market": market, "count": len(records), "data": records}, ensure_ascii=False))
        else:
            print("=" * 100)
            print(f"Stock Screener Results: {market} (Total {len(records)} stocks)")
            print("=" * 100)
            print(f"  {'Code':<15} {'Name':<12} {'Price':>8} {'Chg%':>8} {'MktCap(100M)':>12} {'PE':>8} {'Turn%':>8}")
            print("  " + "-" * 96)
            for r in records:
                mv = r['market_val'] / 1e8 if r['market_val'] > 0 else 0
                print(f"  {r['code']:<15} {r['name']:<12} {r['price']:>8.2f} {r['change_rate']:>8.2f} {mv:>12.2f} {r['pe']:>8.2f} {r['turnover_rate']:>8.2f}")
            print("=" * 100)

    except Exception as e:
        if output_json:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
        else:
            print(f"Error: {e}")
        sys.exit(1)
    finally:
        safe_close(ctx)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stock Screener")
    parser.add_argument("--market", choices=["HK", "US", "SH", "SZ"], default="HK", help="Market")
    parser.add_argument("--min-price", type=float, default=None)
    parser.add_argument("--max-price", type=float, default=None)
    parser.add_argument("--min-market-cap", type=float, default=None, help="Min market cap (in 100 millions)")
    parser.add_argument("--max-market-cap", type=float, default=None, help="Max market cap (in 100 millions)")
    parser.add_argument("--min-pe", type=float, default=None)
    parser.add_argument("--max-pe", type=float, default=None)
    parser.add_argument("--min-pb", type=float, default=None)
    parser.add_argument("--max-pb", type=float, default=None)
    parser.add_argument("--min-change-rate", type=float, default=None, help="Min change rate (%%)")
    parser.add_argument("--max-change-rate", type=float, default=None, help="Max change rate (%%)")
    parser.add_argument("--min-volume", type=int, default=None)
    parser.add_argument("--min-turnover-rate", type=float, default=None, help="Min turnover rate (%%)")
    parser.add_argument("--max-turnover-rate", type=float, default=None, help="Max turnover rate (%%)")
    parser.add_argument("--sort", choices=["market_val", "price", "volume", "turnover", "turnover_rate", "change_rate", "pe", "pb"],
                        default=None, help="Sort field")
    parser.add_argument("--asc", action="store_true", help="Sort ascending (default: descending)")
    parser.add_argument("--limit", type=int, default=20, help="Number of results (default: 20)")
    parser.add_argument("--json", action="store_true", dest="output_json", help="Output in JSON format")
    args = parser.parse_args()

    get_stock_filter(
        market=args.market, limit=args.limit, sort=args.sort, asc=args.asc,
        output_json=args.output_json,
        min_price=args.min_price, max_price=args.max_price,
        min_market_cap=args.min_market_cap, max_market_cap=args.max_market_cap,
        min_pe=args.min_pe, max_pe=args.max_pe,
        min_pb=args.min_pb, max_pb=args.max_pb,
        min_change_rate=args.min_change_rate, max_change_rate=args.max_change_rate,
        min_volume=args.min_volume,
        min_turnover_rate=args.min_turnover_rate, max_turnover_rate=args.max_turnover_rate,
    )
