/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        /** @see src/styles/platform-palette.css */
        platform: {
          canvas: 'var(--bg-canvas)',
          sidebar: 'var(--bg-sidebar)',
          hover: 'var(--bg-hover)',
          border: 'var(--border)',
          'border-input': 'var(--border-input)',
          ink: 'var(--text-primary)',
          muted: 'var(--text-muted)',
          placeholder: 'var(--text-placeholder)',
          highlight: 'var(--text-highlight)',
          accent: 'var(--accent)',
          'accent-hover': 'var(--accent-hover)',
          'accent-text': 'var(--accent-text)',
          success: 'var(--success)',
          error: 'var(--error)',
          warning: 'var(--warning)',
        },
        primary: {
          50: '#f0f9ff',
          100: '#e0f2fe',
          200: '#bae6fd',
          300: '#7dd3fc',
          400: '#38bdf8',
          500: '#0ea5e9',
          600: '#0284c7',
          700: '#0369a1',
          800: '#075985',
          900: '#0c4a6e',
        },
      },
    },
  },
  plugins: [],
}




