import { ClipboardCheck, FileText, LayoutDashboard, KeyRound, MessageSquare } from 'lucide-react'
import { NavLink } from 'react-router-dom'

const links = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/documents', label: 'Documents', icon: FileText, end: false },
  { to: '/review', label: 'Review', icon: ClipboardCheck, end: false },
  { to: '/chat', label: 'Chat', icon: MessageSquare, end: false },
]

interface NavBarProps {
  onOpenSettings?: () => void
}

export default function NavBar({ onOpenSettings }: NavBarProps) {
  return (
    <nav
      aria-label="Main navigation"
      className="flex w-60 shrink-0 flex-col gap-1 bg-slate-900 p-4 text-slate-300"
    >
      <div className="mb-6 px-3 text-xl font-bold text-white">DocuMind AI</div>
      {links.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            `flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
              isActive ? 'bg-indigo-600 text-white' : 'hover:bg-slate-800 hover:text-white'
            }`
          }
        >
          <Icon size={18} aria-hidden="true" />
          {label}
        </NavLink>
      ))}
      <button
        type="button"
        onClick={onOpenSettings}
        className="mt-auto flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-slate-800 hover:text-white"
      >
        <KeyRound size={18} aria-hidden="true" />
        API token
      </button>
    </nav>
  )
}
