import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MarkdownText } from "./markdown";

describe("MarkdownText", () => {
  it("renders emphasis and a bulleted list instead of literal markdown markers", () => {
    const html = renderToStaticMarkup(
      <MarkdownText content={"**NVDA** looks *volatile*.\n\n- Watch valuation\n- Review sources"} />,
    );

    expect(html).toContain("<strong>NVDA</strong>");
    expect(html).toContain("<em>volatile</em>");
    expect(html).toContain("<ul>");
    expect(html).not.toContain("**NVDA**");
  });

  it("renders a source link, also inside bold text or with brackets in its title", () => {
    const html = renderToStaticMarkup(
      <MarkdownText
        content={"See [Apple files [8-K]](https://www.sec.gov/a) and **[Form 4](https://www.sec.gov/b)**."}
      />,
    );

    expect(html).toContain(
      '<a href="https://www.sec.gov/a" target="_blank" rel="noopener noreferrer">Apple files [8-K]</a>',
    );
    expect(html).toMatch(/<strong><a href="https:\/\/www\.sec\.gov\/b"[^>]*>Form 4<\/a><\/strong>/);
  });

  it("keeps an http address as http", () => {
    const html = renderToStaticMarkup(<MarkdownText content={"[a](http://news.test/a?b=1)"} />);

    expect(html).toContain('href="http://news.test/a?b=1"');
  });

  it("escapes unsafe characters in an address and leaves existing escapes alone", () => {
    const html = renderToStaticMarkup(
      <MarkdownText content={'[a](https://news.test/A_%28b%29%2525?q=1&r=é"<) [bad](https://news.test/\ud800)'} />,
    );

    expect(html).toContain('href="https://news.test/A_%28b%29%2525?q=1&amp;r=%C3%A9%22%3C"');
    expect(html).toMatch(/<\/a> bad<\/p>/);
  });

  it("never turns another kind of address into a link", () => {
    const html = renderToStaticMarkup(
      <MarkdownText content={"[a](javascript:alert) [b](/settings) [c](data:text/html,x)"} />,
    );

    expect(html).not.toContain("<a");
  });
});
