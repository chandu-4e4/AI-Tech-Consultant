import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";
const config = [...next, ...typescript, {
  ignores: [".next/**", "next-env.d.ts", "coverage/**"],
}];
export default config;
