const path = require("node:path");
const { defineConfig } = require("vitest/config");

module.exports = defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  test: {
    environment: "node",
    // next-auth imports "next/server" without the .js ending, which Node's own
    // loader rejects; vitest's loader resolves it.
    server: { deps: { inline: ["next-auth", "@auth/core"] } },
  },
});
