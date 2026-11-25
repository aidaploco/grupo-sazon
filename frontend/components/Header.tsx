import Link from 'next/link'
import ThemeToggle from './ThemeToggle'

export default function Header({ children }: { children?: React.ReactNode }) {
  return (
    <header className="sticky top-0 z-10 border-b border-line bg-bg/85 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] items-center gap-2 px-4 py-3 sm:gap-4">
        <Link href="/" className="flex shrink-0 items-center gap-2 whitespace-nowrap font-semibold tracking-tight">
          <span className="grid size-7 place-items-center rounded-lg bg-accent text-sm font-bold text-accent-ink">S</span>
          Grupo Sazón
        </Link>
        <nav className="flex items-center gap-1 text-sm text-muted">
          <Link href="/" className="rounded-md px-2.5 py-1 hover:bg-soft hover:text-ink">Apply</Link>
          <Link href="/recruiter" className="rounded-md px-2.5 py-1 hover:bg-soft hover:text-ink">Candidates</Link>
        </nav>
        <div className="ml-auto flex items-center gap-2">
          {children}
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}
