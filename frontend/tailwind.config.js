/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        // All colours are CSS variables (see src/index.css) so light/dark themes swap without class churn.
        ink: { DEFAULT: 'rgb(var(--ink) / <alpha-value>)', soft: 'rgb(var(--ink-soft) / <alpha-value>)', mute: 'rgb(var(--ink-mute) / <alpha-value>)' },
        paper: 'rgb(var(--paper) / <alpha-value>)',
        rule: 'rgb(var(--rule) / <alpha-value>)',
        wash: 'rgb(var(--wash) / <alpha-value>)',
        // "turmeric" is the historical token name for the brand accent; it is teal now.
        turmeric: { DEFAULT: 'rgb(var(--accent) / <alpha-value>)', deep: 'rgb(var(--accent-deep) / <alpha-value>)', pale: 'rgb(var(--accent-pale) / <alpha-value>)' },
        teal: { DEFAULT: 'rgb(var(--accent) / <alpha-value>)', deep: 'rgb(var(--accent-deep) / <alpha-value>)', pale: 'rgb(var(--accent-pale) / <alpha-value>)', ink: 'rgb(var(--brand) / <alpha-value>)' },
        brand: 'rgb(var(--brand) / <alpha-value>)',
        ok: { DEFAULT: 'rgb(var(--ok) / <alpha-value>)', pale: 'rgb(var(--ok-pale) / <alpha-value>)' },
        amber: { DEFAULT: 'rgb(var(--amber) / <alpha-value>)', pale: 'rgb(var(--amber-pale) / <alpha-value>)' },
        danger: { DEFAULT: 'rgb(var(--danger) / <alpha-value>)', pale: 'rgb(var(--danger-pale) / <alpha-value>)' },
      },
      fontFamily: {
        sans: [
          '"Atkinson Hyperlegible"',
          '"Noto Sans"',
          '"Noto Sans Devanagari"',
          '"Noto Sans Kannada"',
          '"Noto Sans Telugu"',
          '"Nirmala UI"',
          'system-ui',
          'sans-serif',
        ],
      },
      fontSize: {
        cap: ['0.9375rem', { lineHeight: '1.35rem' }],
        body: ['1.125rem', { lineHeight: '1.65rem' }],
        lead: ['1.375rem', { lineHeight: '1.9rem' }],
        title: ['1.75rem', { lineHeight: '2.2rem' }],
        hero: ['2.25rem', { lineHeight: '2.6rem' }],
      },
      boxShadow: {
        lift: '0 1px 2px rgb(var(--shadow) / .10), 0 4px 14px rgb(var(--shadow) / .07)',
        card: '0 1px 2px rgb(var(--shadow) / .08)',
        mic: '0 8px 0 rgb(var(--accent-deep)), 0 18px 30px rgb(var(--shadow) / .22)',
      },
      keyframes: {
        ring: { '0%': { transform: 'scale(1)', opacity: '.55' }, '100%': { transform: 'scale(1.55)', opacity: '0' } },
        blink: { '0%,100%': { opacity: '1' }, '50%': { opacity: '.35' } },
      },
      animation: {
        ring: 'ring 1.8s ease-out infinite',
        blink: 'blink 1s ease-in-out infinite',
      },
    },
  },
  plugins: [],
};
