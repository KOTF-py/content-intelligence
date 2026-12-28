'use client';

import { useState, useEffect } from 'react';
import { X, Globe, Play, Sparkles, Target, Search, Users, FileText, CheckCircle, ArrowRight } from 'lucide-react';
import Link from 'next/link';

const DISMISS_KEY = 'csip-onboarding-dismissed';

const STEPS = [
  { icon: Globe, label: 'Add your domain', href: '/projects', done: false },
  { icon: Play, label: 'Crawl your content', href: '/projects', done: false },
  { icon: Sparkles, label: 'Generate topic ontology', href: '/coverage', done: false },
  { icon: Target, label: 'Analyze coverage', href: '/coverage', done: false },
  { icon: Search, label: 'Enrich with SEO data', href: '/seo', done: false },
  { icon: Users, label: 'Compare competitors', href: '/competitors', done: false },
  { icon: FileText, label: 'Generate strategy', href: '/reports', done: false },
];

export function OnboardingChecklist({ hasProjects = false }: { hasProjects?: boolean }) {
  const [dismissed, setDismissed] = useState(true);

  useEffect(() => {
    const stored = localStorage.getItem(DISMISS_KEY);
    setDismissed(stored === 'true');
  }, []);

  const handleDismiss = () => {
    localStorage.setItem(DISMISS_KEY, 'true');
    setDismissed(true);
  };

  if (dismissed || hasProjects) return null;

  return (
    <div className="bg-white rounded-xl p-6 shadow-sm border border-sage-200 mb-6 relative overflow-hidden">
      <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-sage-400 via-csip-gold to-sage-500" />

      <button onClick={handleDismiss} className="absolute top-4 right-4 p-1 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors">
        <X className="w-4 h-4" />
      </button>

      <div className="mb-4">
        <h2 className="text-lg font-bold text-csip-text">Set up your workspace</h2>
        <p className="text-sm text-gray-500 mt-1">Follow these steps to discover your first content strategy insights</p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {STEPS.slice(0, 4).map((step, idx) => {
          const Icon = step.icon;
          return (
            <Link key={idx} href={step.href}
              className="flex items-center gap-3 p-3 rounded-xl bg-sage-50 hover:bg-sage-100 transition-colors group">
              <div className="w-7 h-7 rounded-lg bg-sage-200 flex items-center justify-center text-sage-700 group-hover:bg-sage-500 group-hover:text-white transition-colors flex-shrink-0">
                <Icon className="w-3.5 h-3.5" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-xs font-medium text-csip-text">{step.label}</p>
              </div>
              <ArrowRight className="w-3 h-3 text-gray-300 group-hover:text-sage-500 transition-colors flex-shrink-0" />
            </Link>
          );
        })}
      </div>

      <div className="mt-3 flex items-center gap-2">
        <div className="flex-1 bg-sage-100 rounded-full h-1.5">
          <div className="bg-sage-500 rounded-full h-1.5 w-0 transition-all" />
        </div>
        <span className="text-[10px] text-gray-500">0 / 7 complete</span>
      </div>
    </div>
  );
}
