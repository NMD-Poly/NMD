/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        canvas:      '#131313',
        slate:       '#2d2d2d',
        'slate-light': '#3d3d3d',
        mint:        '#3cffd0',
        'mint-dim':  '#1a8f74',
        ultraviolet: '#5200ff',
        'uv-dim':    '#3d00bf',
        'link-blue': '#3860be',
        danger:      '#ff4444',
      },
      borderRadius: {
        card:    '20px',
        feature: '24px',
        pill:    '40px',
      },
      fontFamily: {
        mono: ['PolySans Mono', 'JetBrains Mono', 'monospace'],
      },
    },
  },
  plugins: [],
}
