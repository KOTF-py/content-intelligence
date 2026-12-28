'use client';

import { useState, useEffect, useRef, type ReactNode } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { AccountButton } from '../LocalWorkspace';
import { usePathname } from 'next/navigation';
import {
  House, Folder, Search, ScanLine, ListChecks,
  TrendingUp, Users, Map, Settings, Moon, Sun, Menu, X,
} from 'lucide-react';

const NAV_ITEMS = [
  { href: '/', label: 'Home', icon: House },
  { href: '/projects', label: 'Projects', icon: Folder },
  { href: '/search', label: 'Search queries', icon: Search },
  { href: '/coverage', label: 'Coverage', icon: ScanLine },
  { href: '/gaps', label: 'Gaps', icon: ListChecks },
  { href: '/seo', label: 'Opportunities', icon: TrendingUp },
  { href: '/competitors', label: 'Competitors', icon: Users },
  { href: '/reports', label: 'Strategy', icon: Map },
  { href: '/settings', label: 'Settings', icon: Settings },
];

export function Sidebar({ notifications }: { notifications?: ReactNode }) {
  const pathname = usePathname();
  const trigger = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (!expanded) return;
    const wide = window.matchMedia('(min-width: 768px)');
    const reset = () => setExpanded(false);
    const outside = (event: PointerEvent) => {
      if (!trigger.current?.parentElement?.contains(event.target as Node)) reset();
    };
    wide.addEventListener('change', reset);
    document.addEventListener('pointerdown', outside);
    return () => {
      wide.removeEventListener('change', reset);
      document.removeEventListener('pointerdown', outside);
    };
  }, [expanded]);
  const [dark, setDark] = useState(false);

  useEffect(() => {
    const stored = localStorage.getItem('csip-dark-mode');
    if (stored === 'true') {
      setDark(true);
      document.documentElement.classList.add('dark');
    }
  }, []);

  const toggleDark = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle('dark', next);
    localStorage.setItem('csip-dark-mode', String(next));
  };

  const links = NAV_ITEMS.map(({href, label, icon: Icon}) => (
    <Link key={href} href={href} onClick={() => setExpanded(false)}
      aria-current={pathname === href || pathname.startsWith(href + '/') ? 'page' : undefined}>
      <Icon aria-hidden="true" size={17} strokeWidth={1.75} />
      {label}
    </Link>
  ));

  return (
    <aside className="workspace-rail">
      <Link href="/" className="product-wordmark">
        <span><Image src="/scabera.png" alt="" width={28} height={28} unoptimized priority /></span>
        Content Intelligence
      </Link>
      <div className="page-switcher"
        onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false);
        }}
        onKeyDown={event => {
          if (expanded && event.key === 'Escape') {
            setExpanded(false);
            trigger.current?.focus();
          }
        }}
      >
        <button type="button" className="menu-toggle" aria-label="Navigation" ref={trigger}
          aria-expanded={expanded} aria-controls="page-navigation" onClick={() => setExpanded(!expanded)}>
          {expanded ? <X size={19} /> : <Menu size={19} />}
        </button>
        <nav className="rail-pages" aria-label="Dashboard navigation" id="page-navigation">{links}</nav>
      </div>
      <div className="rail-tools">
        <AccountButton />
        <button
          type="button" className="mode-trigger" onClick={toggleDark}
          aria-label="Toggle dark mode" aria-pressed={dark} title={dark ? 'Use light mode' : 'Use dark mode'}
        >
          {dark ? <Sun size={17} /> : <Moon size={17} />}
        </button>
        {notifications}
      </div>
    </aside>
  );
}
