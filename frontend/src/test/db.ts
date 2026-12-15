import { afterEach, beforeAll, describe } from "vitest";
import { inArray } from "drizzle-orm";
import { db } from "@/lib/db";
import { users } from "@/lib/schema";

// Database tests run only when TEST_DATABASE_URL names a migrated, disposable Postgres
// (CI: the database-schema job; locally: a throwaway database). Otherwise they skip.
export const describeDb = process.env.TEST_DATABASE_URL
  ? describe
  : describe.skip;

const created: string[] = [];

/** Point the app's db() at the test database and remove every user a test made, with
 * everything that cascades from them, after each test. */
export function useTestDatabase() {
  beforeAll(() => {
    process.env.DATABASE_URL = process.env.TEST_DATABASE_URL;
  });
  afterEach(async () => {
    if (created.length)
      await db().delete(users).where(inArray(users.id, created.splice(0)));
  });
}

export const uniqueEmail = () => `t-${crypto.randomUUID()}@example.invalid`;

export async function newUser(values: Partial<typeof users.$inferInsert> = {}) {
  const [user] = await db()
    .insert(users)
    .values({ email: uniqueEmail(), ...values })
    .returning();
  created.push(user.id);
  return user;
}

/** Users a route created on its own (sign-up) still get cleaned up. */
export const track = (id: string) => void created.push(id);
