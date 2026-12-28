// Providers whose terms require a visible credit next to their data. The server names the
// provider; the link comes from this table, so an unknown name draws nothing.
const DATA_CREDITS: Record<string, string> = { CoinGecko: "https://www.coingecko.com" };

export function DataCredits({ sources }: { sources?: string[] }) {
  return (
    <>
      {sources
        ?.filter((name) => Object.hasOwn(DATA_CREDITS, name))
        .map((name) => (
          <a
            className="data-credit"
            key={name}
            href={DATA_CREDITS[name]}
            target="_blank"
            rel="noopener noreferrer"
          >
            Powered by {name}
          </a>
        ))}
    </>
  );
}
