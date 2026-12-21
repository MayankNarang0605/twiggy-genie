import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#FFF5ED",
          100: "#FFE8D4",
          200: "#FCCCA8",
          500: "#E85D04",
          600: "#C2410C",
          700: "#9A3412",
        },
        canvas: "#FAF8F5",
        ink: "#1C1917",
      },
      fontFamily: {
        sans: ["var(--font-jakarta)", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};

export default config;
