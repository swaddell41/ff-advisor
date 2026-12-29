import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Dialog } from '@base-ui/react/dialog'
import {
  ArrowLeftRight,
  ClipboardList,
  Ellipsis,
  GraduationCap,
  House,
  LayoutDashboard,
  Library,
  ListChecks,
  Radio,
  Repeat,
  Trophy,
  UserPlus,
  X,
  type LucideIcon,
} from 'lucide-react'
import { cn } from '@/lib/utils'

type NavItem = {
  to: string
  label: string
  icon: LucideIcon
  /** Other path prefixes that belong to this section (detail pages, redirects). */
  match?: string[]
}

// The four sections that get their own slot in the phone tab bar. Everything
// else lives behind "More". Swap entries here to change what's one tap away.
const PRIMARY: NavItem[] = [
  { to: '/', label: 'My Leagues', icon: House },
  { to: '/live', label: 'Live', icon: Radio },
  { to: '/dynasty', label: 'Dynasty', icon: LayoutDashboard },
  { to: '/trade', label: 'Trade Hub', icon: ArrowLeftRight, match: ['/acquire', '/sell'] },
]

const MORE_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: 'Drafts',
    items: [
      { to: '/draft', label: 'Draft', icon: ClipboardList },
      { to: '/rookie-draft', label: 'Rookie Draft', icon: GraduationCap },
      { to: '/redraft', label: 'Redraft', icon: Repeat },
    ],
  },
  {
    title: 'Weekly',
    items: [
      { to: '/lineup', label: 'Start/Sit', icon: ListChecks },
      { to: '/waivers', label: 'Waivers', icon: UserPlus },
      { to: '/season', label: 'Season', icon: Trophy },
    ],
  },
  {
    title: 'Leagues',
    items: [
      { to: '/leagues', label: 'Browse Leagues', icon: Library, match: ['/trades'] },
    ],
  },
]

const MORE_ITEMS = MORE_GROUPS.flatMap(g => g.items)

// Desktop keeps the original left-to-right order.
const DESKTOP_ORDER: NavItem[] = [
  PRIMARY[0], PRIMARY[1], PRIMARY[2], PRIMARY[3],
  ...MORE_GROUPS[0].items,
  ...MORE_GROUPS[1].items,
  ...MORE_GROUPS[2].items,
]

// Match whole path segments so /trades/123 doesn't light up /trade and
// /rookie-draft doesn't light up /draft.
function isActive(pathname: string, item: NavItem): boolean {
  return [item.to, ...(item.match ?? [])].some(p =>
    p === '/' ? pathname === '/' : pathname === p || pathname.startsWith(p + '/'))
}

/** Second header row on wide screens: every section, underline on the active one. */
export function DesktopNav({ className }: { className?: string }) {
  const { pathname } = useLocation()
  return (
    <nav aria-label="Main" className={cn('items-center gap-5 px-6 overflow-x-auto', className)}>
      {DESKTOP_ORDER.map(item => {
        const active = isActive(pathname, item)
        return (
          <Link
            key={item.to}
            to={item.to}
            aria-current={active ? 'page' : undefined}
            className={cn(
              'shrink-0 whitespace-nowrap py-2.5 -mb-px border-b-2 text-sm transition-colors',
              active
                ? 'border-primary text-foreground font-medium'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            )}
          >
            {item.label}
          </Link>
        )
      })}
    </nav>
  )
}

function TabButtonInner({ icon: Icon, label, active }: { icon: LucideIcon; label: string; active: boolean }) {
  return (
    <>
      <Icon className="size-5" strokeWidth={active ? 2.25 : 1.75} aria-hidden />
      <span className={cn('text-[11px] leading-none whitespace-nowrap', active && 'font-medium')}>{label}</span>
    </>
  )
}

const TAB_CLASS = 'flex flex-col items-center justify-center gap-1 h-14 min-w-0 transition-colors'

/**
 * Phone and tablet navigation: a fixed bottom tab bar with the four main
 * sections plus "More", which opens a bottom sheet with everything else.
 * `sheetFooter` renders under the section list (account, data credit).
 */
export function MobileTabBar({ sheetFooter, className }: { sheetFooter?: React.ReactNode; className?: string }) {
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false)
  const moreActive = MORE_ITEMS.some(item => isActive(pathname, item))

  return (
    <>
      <nav
        aria-label="Main"
        className={cn(
          'fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 backdrop-blur',
          'pb-[env(safe-area-inset-bottom)]',
          className
        )}
      >
        <div className="grid grid-cols-5">
          {PRIMARY.map(item => {
            const active = isActive(pathname, item)
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-current={active ? 'page' : undefined}
                className={cn(TAB_CLASS, active ? 'text-primary' : 'text-muted-foreground active:text-foreground')}
              >
                <TabButtonInner icon={item.icon} label={item.label} active={active} />
              </Link>
            )
          })}
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-haspopup="dialog"
            aria-expanded={open}
            className={cn(TAB_CLASS, moreActive || open ? 'text-primary' : 'text-muted-foreground active:text-foreground')}
          >
            <TabButtonInner icon={Ellipsis} label="More" active={moreActive} />
          </button>
        </div>
      </nav>

      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Portal>
          <Dialog.Backdrop
            className="fixed inset-0 z-50 bg-black/50 duration-150 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0"
          />
          <Dialog.Popup
            className={cn(
              'fixed inset-x-0 bottom-0 z-50 max-h-[85dvh] overflow-y-auto overscroll-contain',
              'border-t border-border bg-card text-card-foreground outline-none',
              'pb-[calc(env(safe-area-inset-bottom)_+_0.75rem)]',
              'duration-200 data-open:animate-in data-open:slide-in-from-bottom data-closed:animate-out data-closed:slide-out-to-bottom'
            )}
          >
            <div className="flex items-center justify-between px-4 pt-3 pb-1">
              <Dialog.Title className="text-[11px] uppercase tracking-wider text-muted-foreground">
                All sections
              </Dialog.Title>
              <Dialog.Close
                aria-label="Close menu"
                className="-mr-2 inline-flex size-11 items-center justify-center text-muted-foreground hover:text-foreground"
              >
                <X className="size-5" aria-hidden />
              </Dialog.Close>
            </div>

            <div className="px-4 space-y-4">
              {MORE_GROUPS.map(group => (
                <section key={group.title}>
                  <h2 className="text-[11px] uppercase tracking-wider text-muted-foreground mb-2">{group.title}</h2>
                  <div className="grid grid-cols-2 gap-2">
                    {group.items.map(item => {
                      const active = isActive(pathname, item)
                      const Icon = item.icon
                      return (
                        <Link
                          key={item.to}
                          to={item.to}
                          onClick={() => setOpen(false)}
                          aria-current={active ? 'page' : undefined}
                          className={cn(
                            'flex items-center gap-3 min-h-12 px-3 border text-sm transition-colors',
                            active
                              ? 'border-primary bg-primary/10 text-foreground font-medium'
                              : 'border-border text-foreground active:bg-accent'
                          )}
                        >
                          <Icon className={cn('size-5 shrink-0', active ? 'text-primary' : 'text-muted-foreground')} aria-hidden />
                          <span className="truncate">{item.label}</span>
                        </Link>
                      )
                    })}
                  </div>
                </section>
              ))}
            </div>

            {sheetFooter && (
              <div className="mt-4 mx-4 pt-3 border-t border-border">
                {sheetFooter}
              </div>
            )}
          </Dialog.Popup>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  )
}
