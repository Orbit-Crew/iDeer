"use client";

import Link from "next/link";

type ErrorProps = {
  error: Error & { digest?: string };
  reset: () => void;
};

export default function RootError({ reset }: ErrorProps) {
  return (
    <main className="mx-auto flex min-h-[50vh] flex-col items-center justify-center gap-4 p-8 text-center">
      <h1 className="type-page-title font-semibold">Something went wrong</h1>
      <p className="text-muted-foreground">
        An unexpected error occurred. Please try again.
      </p>
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => reset()}
          className="bg-primary text-primary-foreground type-supporting rounded-md px-4 py-2"
        >
          Try again
        </button>
        <Link href="/" className="type-supporting underline">
          Back to home
        </Link>
      </div>
    </main>
  );
}
