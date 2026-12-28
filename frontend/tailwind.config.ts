import type { Config } from 'tailwindcss';

const config: Config = {
  darkMode: ['class'],
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './components/**/*.{js,ts,jsx,tsx,mdx}',
    './lib/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Poppins', 'system-ui', 'Segoe UI', 'sans-serif'],
      },
      colors: {
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        ring: 'hsl(var(--ring))',
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        primary: {
          DEFAULT: 'hsl(var(--primary))',
          foreground: 'hsl(var(--primary-foreground))',
        },
        secondary: {
          DEFAULT: 'hsl(var(--secondary))',
          foreground: 'hsl(var(--secondary-foreground))',
        },
        muted: {
          DEFAULT: 'hsl(var(--muted))',
          foreground: 'hsl(var(--muted-foreground))',
        },
        accent: {
          DEFAULT: 'hsl(var(--accent))',
          foreground: 'hsl(var(--accent-foreground))',
        },
        card: {
          DEFAULT: 'hsl(var(--card))',
          foreground: 'hsl(var(--card-foreground))',
        },
        sage: {
          50: '#f6f7f4',
          100: '#e3f7e9',
          150: '#ddf2e3',
          200: '#e6e2d9',
          250: '#cddacf',
          300: '#c0ccc3',
          400: '#7b9487',
          500: '#207447',
          600: '#1b643f',
          700: '#144b32',
          800: '#163e2b',
          900: '#101b17',
          950: '#0a0f14',
        },
        csip: {
          bg: '#f7f5f0',
          sidebar: '#ffffff',
          dark: '#0a0f14',
          gold: '#19733d',
          accent: '#126335',
          text: '#0a0f14',
        },
      },
    },
  },
  plugins: [],
};

export default config;
