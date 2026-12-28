"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";

// Quotes for stocks on any exchange come from Yahoo Finance: unofficial, possibly delayed, never
// real-time. Everything on screen says so (the server's `note`), and nothing here says "live".
export type Quote = {
  symbol: string;
  name: string | null;
  exchange: string | null;
  currency: string;
  quoted_in: string | null;
  price: number;
  previous_close: number | null;
  change: number | null;
  change_percent: number | null;
  as_of: string;
  market: "open" | "closed" | "unknown";
  source: string;
  note: string;
};

// A US ticker (AAPL, or a share class BRK.B) keeps its research page. Anything else (7203.T, ULVR.L,
// MC.PA, RELIANCE.NS) is a quote page. shortcut: a one-letter suffix A-E is read as a US share class;
// no exchange suffix Yahoo uses is a letter in that range.
export const isForeignSymbol = (symbol: string) => !/^[A-Z]{1,5}(\.[A-E])?$/.test(symbol);

export function formatPrice(value: number, currency: string) {
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      maximumFractionDigits: Math.abs(value) < 10 ? 4 : 2,
    }).format(value);
  } catch {
    return `${currency} ${value}`; // not a currency code Intl knows
  }
}

const hundredths: Record<string, string> = {
  GBp: "pence",
  GBX: "pence",
  ZAc: "cents",
  ZAC: "cents",
  ILA: "agorot",
};

export function QuoteCard({ quote: q }: { quote: Quote }) {
  const up = (q.change ?? 0) >= 0;
  const when = new Date(q.as_of).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
  return (
    <section className="panel detail-chart">
      <div className="card-row">
        <div>
          <div className="portfolio-value">{formatPrice(q.price, q.currency)}</div>
          {q.change !== null && q.change_percent !== null && (
            <span className={up ? "positive" : "negative"}>
              {up ? "+" : ""}
              {q.change.toFixed(Math.abs(q.price) < 10 ? 4 : 2)} ({up ? "+" : ""}
              {q.change_percent.toFixed(2)}%) since the previous close
            </span>
          )}
        </div>
        <span className="quote-market">
          {q.exchange ? `${q.exchange} · ` : ""}
          {q.market === "open"
            ? "Market open"
            : q.market === "closed"
              ? "Market closed"
              : "Market status unknown"}
        </span>
      </div>
      <p className="quote-note">
        {q.market === "closed" ? "Last close" : "Last trade"} {when}. {q.note}
        {q.quoted_in && hundredths[q.quoted_in]
          ? ` The exchange quotes this stock in ${hundredths[q.quoted_in]}; it is shown here in ${q.currency}.`
          : ""}
        {q.market === "open" ? " This page refreshes every minute." : ""}
      </p>
    </section>
  );
}

export function LiveQuote({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["quote", symbol],
    retry: 1,
    // Refresh while someone is looking (react-query pauses in a hidden tab); a closed market barely moves.
    refetchInterval: (query) => (query.state.data?.market === "closed" ? 5 * 60_000 : 60_000),
    queryFn: async () => {
      const r = await fetch(`/api/service/quotes/${encodeURIComponent(symbol)}`);
      if (!r.ok) throw new Error(r.status === 404 ? "No quote for that ticker" : "Quote unavailable");
      return ((await r.json()) as { data: Quote }).data;
    },
  });
  if (q.isPending) return <section className="panel detail-chart"><div className="empty-state">Loading quote…</div></section>;
  if (q.isError)
    return (
      <section className="panel detail-chart">
        <div role="alert" className="error-box">
          {q.error.message} for {symbol}.
          <button onClick={() => void q.refetch()}>Try again</button>
        </div>
      </section>
    );
  return <QuoteCard quote={q.data} />;
}

type Found = { symbol: string; name: string | null; exchange: string | null };

export function ForeignStockSearch() {
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(text.trim()), 300);
    return () => clearTimeout(timer);
  }, [text]);
  const q = useQuery({
    queryKey: ["quote-search", term],
    enabled: term.length >= 2,
    staleTime: 5 * 60_000,
    retry: 0,
    queryFn: async () => {
      const r = await fetch(`/api/service/quotes/search?q=${encodeURIComponent(term)}`);
      if (!r.ok) throw new Error("Search unavailable");
      return ((await r.json()) as { data: { results: Found[] } }).data.results;
    },
  });
  return (
    <section className="panel quote-search">
      <div className="search">
        <Search size={15} />
        <input
          aria-label="Find a stock on any exchange"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Find a stock on any exchange: a name or a ticker like 7203.T…"
        />
      </div>
      {term.length >= 2 && q.isPending && <p className="quote-note">Searching…</p>}
      {q.isError && <p className="quote-note">Search is unavailable right now.</p>}
      {q.data && !q.data.length && <p className="quote-note">No stocks found for “{term}”.</p>}
      {q.data && q.data.length > 0 && (
        <ul className="quote-results">
          {q.data.map((r) => (
            <li key={r.symbol}>
              <Link href={`/stocks/${r.symbol}`}>
                <strong>{r.symbol}</strong> {r.name} <small>{r.exchange}</small>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
