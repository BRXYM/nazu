import { readFileSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";

const version = readFileSync(new URL("../VERSION", import.meta.url), "utf8").trim();
export default {
  plugins: [tailwindcss()],
  define: { __APP_VERSION__: JSON.stringify(version) },
};
