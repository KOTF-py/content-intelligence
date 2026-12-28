import '../settings.css';
import { redirect } from 'next/navigation';
import Billing from '@/components/Billing';

export default function Page() {
  if (process.env.NEXT_PUBLIC_CSIP_AUTH === 'local') redirect('/settings?tab=billing');
  return <Billing />;
}
