// Tailwind build config. After adding or changing classes in templates/, aidwatch/ or static/js/, rebuild the stylesheet:
//   npx tailwindcss@3 -c tailwind.config.js -o static/css/tailwind.css --minify
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

module.exports = {
  content: ['./templates/**/*.html', './aidwatch/**/*.py', './static/js/app.js', './static/js/pages/*.js'],
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        sans: ['Geist', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['"Geist Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      colors: {
        brand: {
          DEFAULT: '#86BC25',
          hover: '#76a81e',
          fg: token('brand-fg'),
        },
        canvas: token('canvas'),
        surface: { DEFAULT: token('surface'), hover: token('surface-hover') },
        elevated: { DEFAULT: token('elevated'), hover: token('elevated-hover') },
        ink: token('ink'),
        fg: { DEFAULT: token('fg'), 2: token('fg-2'), 3: token('fg-3'), 4: token('fg-4') },
      },
      fontFeatureSettings: { tnum: '"tnum"' },
    },
  },
};
