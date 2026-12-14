/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./src/**/*.{js,jsx,html}', './index.html'],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: '#3D5AFE', 600: '#3049D8' },
        ink: '#1A1A2E',
        primary: 'hsl(var(--primary))', // set per theme in styles.css
      },
      spacing: { 18: '4.5rem' },
      borderRadius: { card: '12px' },
      fontFamily: { sans: ['Inter', ...defaultTheme.fontFamily.sans] },
    },
  },
  plugins: [require('@tailwindcss/forms')],
}
