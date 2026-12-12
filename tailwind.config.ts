import type { Config } from "tailwindcss";
import typography from "@tailwindcss/typography";

export default {
	content: ["./index.html", "./src/**/*.{ts,tsx}"],
	theme: {
		extend: {
			colors: {
				border: 'hsl(var(--border))',
				background: 'hsl(var(--background))',
				foreground: 'hsl(var(--foreground))',
				muted: {
					DEFAULT: 'hsl(var(--muted))',
					foreground: 'hsl(var(--muted-foreground))'
				},
				overcomer: {
					DEFAULT: '#8A6E3C', // gold accent
					light: '#D4B978',
					dark: '#50412E',
				},
			},
			keyframes: {
				'fade-in': {
					'0%': { opacity: '0' },
					'100%': { opacity: '1' }
				},
				'fade-up': {
					'0%': { opacity: '0', transform: 'translateY(20px)' },
					'100%': { opacity: '1', transform: 'translateY(0)' }
				},
			},
			animation: {
				'fade-in': 'fade-in 0.7s ease-in-out',
				'fade-up': 'fade-up 0.7s ease-out',
			},
			fontFamily: {
				'playfair': ['"Playfair Display"', 'serif'],
				'montserrat': ['Montserrat', 'sans-serif'],
			},
		}
	},
	plugins: [typography],
} satisfies Config;
