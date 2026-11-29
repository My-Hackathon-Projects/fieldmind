import js from "@eslint/js";
import globals from "globals";

const rules = {
  "no-shadow": "error",
  "no-unused-vars": ["error", { args: "all", caughtErrors: "all" }],
  eqeqeq: ["error", "always"],
  "prefer-const": "error",
  "no-var": "error",
  "no-implicit-globals": "error",
  "no-param-reassign": "error",
  "no-console": ["error", { allow: ["warn", "error"] }],
};

export default [
  // Third-party files are kept byte for byte as their authors published them.
  { ignores: ["web/vendor/"] },
  js.configs.recommended,
  {
    files: ["web/js/**/*.js"],
    languageOptions: { sourceType: "module", globals: globals.browser },
    rules,
  },
  {
    // The page registers the service worker as a classic script, not a module.
    files: ["web/sw.js"],
    languageOptions: { sourceType: "script", globals: globals.serviceworker },
    rules,
  },
];
