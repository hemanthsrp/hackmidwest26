import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { formatPrice, isForeignSymbol, QuoteCard, type Quote } from "./live-quote";

const toyota: Quote = {
  symbol: "7203.T",
  name: "Toyota Motor Corporation",
  exchange: "Tokyo",
  currency: "JPY",
  quoted_in: null,
  price: 3541,
  previous_close: 3540,
  change: 1,
  change_percent: 0.03,
  as_of: "2026-12-28T06:24:59Z",
  market: "closed",
  source: "Yahoo Finance (yfinance)",
  note: "Unofficial Yahoo Finance data. It can be delayed or wrong and is not real-time.",
};

describe("isForeignSymbol", () => {
  it("keeps US tickers on the research page and sends the rest to the quote page", () => {
    for (const s of ["AAPL", "BRK.B", "BF.A", "F", "GOOGL"]) expect(isForeignSymbol(s)).toBe(false);
    // One-letter exchange suffixes (London .L, Tokyo .T, Venture .V) look like share classes but are not.
    for (const s of ["7203.T", "ULVR.L", "SHOP.V", "MC.PA", "RELIANCE.NS", "SHOP.TO", "BRK-B", "0700.HK"])
      expect(isForeignSymbol(s)).toBe(true);
  });
});

describe("formatPrice", () => {
  it("shows the price in its own currency, and falls back for a code Intl does not know", () => {
    expect(formatPrice(3541, "JPY")).toContain("3,541");
    expect(formatPrice(373.2, "EUR")).toContain("€373.20");
    expect(formatPrice(51.11, "GBP")).toContain("£51.11");
    expect(formatPrice(5, "NOTACODE")).toBe("NOTACODE 5");
  });
});

describe("QuoteCard", () => {
  it("shows the price, change, exchange, market state and the unofficial note, and never says live or real-time on its own", () => {
    const html = renderToStaticMarkup(<QuoteCard quote={toyota} />);

    expect(html).toContain("3,541");
    expect(html).toContain("+1.00 (+0.03%) since the previous close");
    expect(html).toContain("Tokyo · Market closed");
    expect(html).toContain("Last close");
    expect(html).toContain("not real-time");
    expect(html).not.toMatch(/\blive\b/i);
    expect(html).not.toContain("refreshes every minute");
  });

  it("says the page refreshes only while the market is open, colours a fall, and names the pence conversion", () => {
    const html = renderToStaticMarkup(
      <QuoteCard
        quote={{ ...toyota, market: "open", currency: "GBP", quoted_in: "GBp", price: 51.11, change: -1.2, change_percent: -2.29 }}
      />,
    );

    expect(html).toContain("Market open");
    expect(html).toContain("refreshes every minute");
    expect(html).toContain("negative");
    expect(html).toContain("-1.20 (-2.29%)");
    expect(html).toContain("quotes this stock in pence; it is shown here in GBP");
  });

  it("leaves the change out when there is no previous close", () => {
    const html = renderToStaticMarkup(<QuoteCard quote={{ ...toyota, change: null, change_percent: null, previous_close: null }} />);

    expect(html).not.toContain("since the previous close");
  });
});
