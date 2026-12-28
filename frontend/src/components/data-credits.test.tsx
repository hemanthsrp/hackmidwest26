import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DataCredits } from "./data-credits";

describe("DataCredits", () => {
  it("shows a linked credit for a provider whose terms ask for one", () => {
    const html = renderToStaticMarkup(<DataCredits sources={["CoinGecko"]} />);

    expect(html).toContain("Powered by CoinGecko");
    expect(html).toContain('href="https://www.coingecko.com"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it("draws nothing for no sources or for a name the table does not know", () => {
    expect(renderToStaticMarkup(<DataCredits />)).toBe("");
    expect(renderToStaticMarkup(<DataCredits sources={[]} />)).toBe("");
    expect(renderToStaticMarkup(<DataCredits sources={["Evil", "constructor", "__proto__"]} />)).toBe("");
  });
});
