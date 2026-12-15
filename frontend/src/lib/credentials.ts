import { randomBytes } from "node:crypto";
import { eq } from "drizzle-orm";
import { z } from "zod";
import { db } from "@/lib/db";
import { users } from "@/lib/schema";
import { hashPassword, verifyPassword } from "@/lib/security";
import { canSignInWithPassword } from "@/lib/account";
import { clientAddress, rateLimit } from "@/lib/server";

const credentials = z.object({
  email: z.email().transform((x) => x.toLowerCase()),
  password: z.string().min(1).max(1024),
});

// A real hash to check against when there is no usable account, made once.
let decoy: Promise<string> | undefined;
const decoyHash = () =>
  (decoy ??= hashPassword(randomBytes(16).toString("hex")));

export async function authorizeCredentials(raw: unknown, request: Request) {
  const p = credentials.safeParse(raw);
  if (!p.success || !process.env.DATABASE_URL) return null;
  const { email, password } = p.data;
  const ip = clientAddress(request.headers);
  const allowed =
    (!ip || (await rateLimit(`login-ip:${ip}`, 30))) &&
    // Tries are counted per address, so a stranger cannot use up the account's own.
    (await rateLimit(`login:${email}:${ip}`)) &&
    // Guessing spread over many addresses is still capped.
    (await rateLimit(`login:${email}`, 50));
  if (!allowed) return null;
  const [user] = await db().select().from(users).where(eq(users.email, email));
  const usable = canSignInWithPassword(user);
  // Unknown and unverified accounts pay for a hash too, so the time taken does not
  // reveal which emails have an account.
  const valid = await verifyPassword(
    password,
    usable ? user.passwordHash! : await decoyHash(),
  );
  if (!usable || !valid) return null;
  return {
    id: user.id,
    name: user.name,
    email: user.email,
    image: user.image,
  };
}
