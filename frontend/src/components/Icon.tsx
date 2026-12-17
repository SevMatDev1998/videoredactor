const PATHS = {
  plus: 'M12 5v14M5 12h14',
  tools: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  camera:
    'M7 3.5h10A3.5 3.5 0 0 1 20.5 7v10a3.5 3.5 0 0 1-3.5 3.5H7A3.5 3.5 0 0 1 3.5 17V7A3.5 3.5 0 0 1 7 3.5ZM12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8ZM17 7h.01',
  text: 'M5 6h14M12 6v13M9 19h6',
  voice:
    'M12 3.5a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0v-5a3 3 0 0 1 3-3ZM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21',
  music:
    'M9 18V5.5l10-2V16M9 18a2.5 2.5 0 1 1-5 0a2.5 2.5 0 0 1 5 0ZM19 16a2.5 2.5 0 1 1-5 0a2.5 2.5 0 0 1 5 0Z',
  clean: 'M4 20h16M7 16l9-10 4 4-7 7H9Z',
  brand: 'M12 4l2.4 5 5.6.7-4.1 3.8 1.1 5.5-5-2.8-5 2.8 1.1-5.5L4 9.7 9.6 9Z',
  chart: 'M4 20h16M7 16v-5M12 16V5M17 16V9',
  down: 'M5 9l7 7 7-7',
}

export type IconName = keyof typeof PATHS

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  )
}
