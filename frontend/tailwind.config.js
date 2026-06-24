/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#0f100e',
        slate: '#181a17',
        'slate-light': '#2b302a',
        mint: '#b6f7c9',
        'mint-dim': '#5aa678',
        ultraviolet: '#a99df5',
        'uv-dim': '#615993',
        'link-blue': '#9cbcff',
        danger: '#ff766b',
      },
      borderRadius: {
        card: '8px',
        feature: '10px',
        pill: '999px',
      },
      fontFamily: {
        sans: [
          'Inter',
          'ui-sans-serif',
          'system-ui',
          '-apple-system',
          'BlinkMacSystemFont',
          'Segoe UI',
          'sans-serif',
        ],
        mono: ['JetBrains Mono', 'SFMono-Regular', 'ui-monospace', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
};
