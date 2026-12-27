import { type Session, sessionAge } from "./session.js";

/** Thirty minutes, in seconds. */
const LIMIT = 30 * 60;

/** Whether a session is too old to go on. */
export function isExpired(session: Session, now: number): boolean {
  return sessionAge(session, now) > LIMIT;
}
