export interface Session {
  id: string;
  /** Milliseconds since 1970. */
  startedAt: number;
}

/** The age of a session, in seconds. */
export function sessionAge(session: Session, now: number): number {
  return Math.floor((now - session.startedAt) / 1000);
}
