import { afterEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SupportContact } from "./support-contact";

describe("SupportContact", () => {
  afterEach(() => {
    delete process.env.SUPPORT_EMAIL;
  });

  it("links the published address", () => {
    process.env.SUPPORT_EMAIL = " help@example.com ";
    expect(renderToStaticMarkup(<SupportContact />)).toBe(
      '<a href="mailto:help@example.com">help@example.com</a>',
    );
  });

  it("says no contact is published when the setting is empty or not an address", () => {
    for (const value of [undefined, "", "not an address"]) {
      if (value === undefined) delete process.env.SUPPORT_EMAIL;
      else process.env.SUPPORT_EMAIL = value;
      expect(renderToStaticMarkup(<SupportContact />)).toContain(
        "no public contact address",
      );
    }
  });
});
