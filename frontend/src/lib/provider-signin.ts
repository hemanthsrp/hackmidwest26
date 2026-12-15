import { eq } from "drizzle-orm";
import { db } from "@/lib/db";
import { users } from "@/lib/schema";

/** Whether someone arriving through Google, Apple or Microsoft may sign in. */
export async function allowSignIn({
  account,
  user,
  profile,
}: {
  account?: { provider?: string } | null;
  user: { email?: string | null };
  profile?: { email_verified?: unknown };
}) {
  if (account?.provider === "credentials") return true;
  if (!process.env.DATABASE_URL) return false;
  const email = user.email?.toLowerCase();
  if (!email) return false;
  const [existing] = await db()
    .select()
    .from(users)
    .where(eq(users.email, email));
  if (!existing && process.env.ALLOW_REGISTRATION !== "true") return false;
  if (account?.provider === "google" && profile?.email_verified !== true)
    return false;
  return true;
}
