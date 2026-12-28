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

  it("never turns another kind of address into a link", () => {
    const html = renderToStaticMarkup(
      <MarkdownText content={"[a](javascript:alert) [b](/settings) [c](data:text/html,x)"} />,
    );

    expect(html).not.toContain("<a");
  });
});
