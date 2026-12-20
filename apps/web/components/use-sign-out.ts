"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@mykhaya/api-client";
import { useAuth } from "./auth-provider";
import { nativeLogout } from "./native-auth";
import { isNativeShell } from "./native-runtime";

/** Sign out from any surface that offers it (the header's profile menu, the
 *  desktop rail's member card). `onSignedOut` runs after a successful sign-out,
 *  before the redirect, so the caller can close its menu. */
export function useSignOut() {
  const router = useRouter();
  const { clearSession } = useAuth();
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);

  async function signOut(onSignedOut?: () => void) {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError(null);
    try {
      // Native source of truth: revokes the Keychain-backed bearer session
      // (see components/native-auth.ts), never the browser cookie
      // /auth/logout — the two transports are never merged.
      if (isNativeShell()) {
        await nativeLogout();
      } else {
        await api.post("/auth/logout", {});
      }
      // Clears in-memory user/status so no protected route can keep
      // rendering, or be restored via browser Back, once the server
      // session is gone — see auth-provider.tsx's clearSession doc comment.
      clearSession();
      onSignedOut?.();
      router.push("/login");
    } catch {
      // Keep the user authenticated and the menu open on failure — never
      // clear local state and pretend logout succeeded.
      setSignOutError("Sign out failed. Please try again.");
    } finally {
      setSigningOut(false);
    }
  }

  return { signOut, signingOut, signOutError };
}
