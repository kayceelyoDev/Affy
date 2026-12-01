/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        hero: 'var(--hero-band)',
        canvas: 'var(--bg)',
        well: 'var(--well)',
        accent: 'var(--accent)',
        bg: {
          light: '#FAF9F5',
          dark: '#0A0A0C',
        },
        surface: {
          light: '#FDFCF9',
          dark: '#101014',
        },
        raised: {
          light: '#FFFFFF',
          dark: '#16161C',
        },
        hairline: {
          light: 'rgba(20, 20, 22, 0.08)',
          dark: 'rgba(255, 255, 255, 0.09)',
        },
        txt: {
          primary: {
            light: '#141416',
            dark: '#F4F4F5',
          },
          secondary: {
            light: '#52525B',
            dark: '#A1A1AA',
          },
          tertiary: {
            light: '#71717A',
            dark: '#71717A',
          },
        },
      },
      borderRadius: {
        'control': '10px',
        'card': '16px',
      },
      boxShadow: {
        'apple': '0 1px 2px rgba(15, 23, 42, 0.03), 0 4px 14px rgba(15, 23, 42, 0.025)',
        'apple-hover': '0 2px 6px rgba(15, 23, 42, 0.05), 0 10px 24px rgba(15, 23, 42, 0.04)',
      },
      fontFamily: {
        sans: ['-apple-system', 'BlinkMacSystemFont', '"SF Pro Text"', '"SF Pro Display"', '"Inter"', 'system-ui', 'sans-serif'],
      },
      letterSpacing: {
        tightest: '-0.015em',
      },
    },
  },
  plugins: [],
}
