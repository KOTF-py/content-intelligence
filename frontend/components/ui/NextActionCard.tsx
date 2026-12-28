'use client';

import Link from 'next/link';
import {
  FolderKanban, Globe, Play, Sparkles, Zap, Search,
  Users, FileText, ArrowRight, CheckCircle,
} from 'lucide-react';

export type ProjectStage =
  | 'no_project'
  | 'no_domain'
  | 'not_crawled'
  | 'no_ontology'
  | 'no_coverage'
  | 'no_seo'
  | 'no_competitors'
  | 'ready'
  | 'complete';

interface StageConfig {
  label: string;
  description: string;
  href: string;
  icon: React.ElementType;
  actionLabel: string;
  secondaryLabel?: string;
  secondaryHref?: string;
}

const STAGE_CONFIG: Record<ProjectStage, StageConfig> = {
  no_project: {
    label: 'Get Started',
    description: 'Create your first project to begin analyzing content gaps.',
    href: '/projects',
    icon: FolderKanban,
    actionLabel: 'Create Project',
  },
  no_domain: {
    label: 'Add Your Domain',
    description: 'Add the URL of the website you want to analyze.',
    href: '/projects',
    icon: Globe,
    actionLabel: 'Add Domain',
  },
  not_crawled: {
    label: 'Crawl Your Content',
    description: 'Fetch and index your pages to check which topics they cover.',
    href: '/projects',
    icon: Play,
    actionLabel: 'Start Crawl',
  },
  no_ontology: {
    label: 'Generate Topic Ontology',
    description: 'Let AI map your content into a structured topic tree.',
    href: '/coverage',
    icon: Sparkles,
    actionLabel: 'Generate Ontology',
  },
  no_coverage: {
    label: 'Analyze Coverage',
    description: 'Score how well each topic is covered across depth, freshness, and authority.',
    href: '/coverage',
    icon: Zap,
    actionLabel: 'Run Analysis',
  },
  no_seo: {
    label: 'Enrich with SEO Data',
    description: 'Fetch search volume and difficulty for your content gaps.',
    href: '/seo',
    icon: Search,
    actionLabel: 'Enrich with SEO',
    secondaryLabel: 'Skip to competitors',
    secondaryHref: '/competitors',
  },
  no_competitors: {
    label: 'Add Competitors',
    description: 'Compare your coverage against competitor domains.',
    href: '/competitors',
    icon: Users,
    actionLabel: 'Add Competitors',
    secondaryLabel: 'Skip to strategy',
    secondaryHref: '/reports',
  },
  ready: {
    label: 'Generate Strategy',
    description: 'All data is ready. Generate AI-powered content strategy recommendations.',
    href: '/reports',
    icon: FileText,
    actionLabel: 'Generate Strategy',
  },
  complete: {
    label: 'Strategy Ready',
    description: 'Your content strategy has been generated. Review and export your recommendations.',
    href: '/reports',
    icon: CheckCircle,
    actionLabel: 'View Strategy',
  },
};

export function getProjectStage(project: {
  domain_count: number;
} | null, extras?: {
  hasCrawled?: boolean;
  hasOntology?: boolean;
  hasCoverage?: boolean;
  hasSeo?: boolean;
  hasCompetitors?: boolean;
  hasStrategy?: boolean;
}): ProjectStage {
  if (!project) return 'no_project';
  if (project.domain_count === 0) return 'no_domain';
  if (!extras?.hasCrawled) return 'not_crawled';
  if (!extras?.hasOntology) return 'no_ontology';
  if (!extras?.hasCoverage) return 'no_coverage';
  if (!extras?.hasSeo) return 'no_seo';
  if (!extras?.hasCompetitors) return 'no_competitors';
  if (!extras?.hasStrategy) return 'ready';
  return 'complete';
}

export function NextActionCard({ stage, compact = false }: { stage: ProjectStage; compact?: boolean }) {
  const config = STAGE_CONFIG[stage];
  const Icon = config.icon;

  if (compact) {
    return (
      <Link
        href={config.href}
        className="flex items-center gap-3 p-4 bg-sage-500 text-white rounded-xl hover:bg-sage-600 transition-colors"
      >
        <Icon className="w-5 h-5 flex-shrink-0" />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium">{config.actionLabel}</p>
          <p className="text-xs text-white/70 truncate">{config.description}</p>
        </div>
        <ArrowRight className="w-4 h-4 flex-shrink-0" />
      </Link>
    );
  }

  return (
    <div className="bg-white rounded-xl p-6 shadow-sm border border-sage-200">
      <div className="flex items-start gap-4">
        <div className="p-3 bg-sage-500 rounded-xl text-white flex-shrink-0">
          <Icon className="w-6 h-6" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-xs text-gray-500 uppercase tracking-wider font-medium mb-1">Next Step</p>
          <h3 className="text-lg font-bold text-csip-text">{config.label}</h3>
          <p className="text-sm text-gray-500 mt-1">{config.description}</p>
          <div className="flex items-center gap-3 mt-4">
            <Link
              href={config.href}
              className="inline-flex items-center gap-2 px-4 py-2 bg-sage-500 text-white rounded-lg text-sm font-medium hover:bg-sage-600 transition-colors"
            >
              {config.actionLabel}
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
            {config.secondaryLabel && config.secondaryHref && (
              <Link
                href={config.secondaryHref}
                className="text-sm text-gray-500 hover:text-csip-text transition-colors"
              >
                {config.secondaryLabel}
              </Link>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

const WORKFLOW_STEPS = [
  { key: 'no_project', label: 'Project' },
  { key: 'no_domain', label: 'Domain' },
  { key: 'not_crawled', label: 'Crawl' },
  { key: 'no_ontology', label: 'Ontology' },
  { key: 'no_coverage', label: 'Coverage' },
  { key: 'no_seo', label: 'SEO' },
  { key: 'no_competitors', label: 'Competitors' },
  { key: 'ready', label: 'Strategy' },
] as const;

export function ProgressStepper({ currentStage }: { currentStage: ProjectStage }) {
  const currentIdx = WORKFLOW_STEPS.findIndex((s) => s.key === currentStage);
  const completedIdx = currentStage === 'complete' ? WORKFLOW_STEPS.length : currentIdx;

  return (
    <div className="grid grid-cols-2 gap-y-3 sm:flex sm:items-center sm:gap-1 w-full">
      {WORKFLOW_STEPS.map((step, idx) => {
        const isComplete = idx < completedIdx;
        const isCurrent = idx === completedIdx;
        return (
          <div key={step.key} className="flex-1 flex flex-col items-center">
            <div className="flex items-center justify-center w-full">
              {idx > 0 && (
                <div className={`hidden sm:block flex-1 h-0.5 ${isComplete ? 'bg-sage-500' : 'bg-sage-200'}`} />
              )}
              <div
                className={`w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-bold flex-shrink-0 ${
                  isComplete
                    ? 'bg-sage-500 text-white'
                    : isCurrent
                      ? 'bg-csip-gold text-white'
                      : 'bg-sage-100 text-sage-400'
                }`}
              >
                {isComplete ? (
                  <CheckCircle className="w-3.5 h-3.5" />
                ) : (
                  idx + 1
                )}
              </div>
              {idx < WORKFLOW_STEPS.length - 1 && (
                <div className={`hidden sm:block flex-1 h-0.5 ${isComplete ? 'bg-sage-500' : 'bg-sage-200'}`} />
              )}
            </div>
            <span className={`text-xs sm:text-[10px] mt-1.5 font-medium ${
              isComplete ? 'text-sage-700' : isCurrent ? 'text-csip-gold' : 'text-gray-400'
            }`}>
              {step.label}
            </span>
          </div>
        );
      })}
    </div>
  );
}
