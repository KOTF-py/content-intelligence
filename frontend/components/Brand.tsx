import Image from 'next/image';

export function Scabera({ compact = false }: { compact?: boolean }) {
  return (
    <span className={'inline-flex items-center gap-2 font-bold tracking-[-0.045em] ' + (compact ? 'text-xl' : 'text-2xl')}>
      <span className={'relative shrink-0 overflow-hidden ' + (compact ? 'h-8 w-8' : 'h-10 w-10')}>
        <Image src="/scabera.png" alt="" fill unoptimized priority className="scale-[2.05]" />
      </span>
      Scabera
    </span>
  );
}

export function BusinessContact({ children }: { children: React.ReactNode }) {
  return (
    <a className="font-medium underline underline-offset-4 hover:text-emerald-700 dark:hover:text-emerald-300"
       href="mailto:reda@scabera.com?subject=Content%20Intelligence%20%7C%20Business%20licensing%20and%20setup">
      {children}
    </a>
  );
}
