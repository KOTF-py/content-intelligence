import '../settings/settings.css';
import { redirect } from 'next/navigation';
import Administration from '@/components/Administration';

export default function Page() {
  if (process.env.NEXT_PUBLIC_CSIP_AUTH === 'local') redirect('/settings?tab=activity');
  return <Administration />;
}
