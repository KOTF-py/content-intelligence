import { SignIn } from '@clerk/nextjs';

export default function SignInPage() {
  return (
    <div className="min-h-screen bg-csip-bg flex items-center justify-center p-6">
      <SignIn forceRedirectUrl="/" signUpUrl="/sign-up" />
    </div>
  );
}
