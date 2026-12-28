import { SignUp } from '@clerk/nextjs';

export default function SignUpPage() {
  return (
    <div className="min-h-screen bg-csip-bg flex items-center justify-center p-6">
      <SignUp forceRedirectUrl="/" signInUrl="/sign-in" />
    </div>
  );
}
